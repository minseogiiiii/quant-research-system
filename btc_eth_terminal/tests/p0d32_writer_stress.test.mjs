/* Offline actual writer stress; byte padding is synthetic, not venue traffic. */
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
import {test} from 'node:test';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';

const UTC='2026-01-01T00:00:00.000Z';
const FRAME=9_000_000, BUDGET=500_000_000, QUEUE=32*1024**2;
const MIN_FREE=6_988_709_120n, RESERVE=4*1024**3;
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');

function frame(seq,size){
 const make=fixture_padding=>{
  const raw_text=JSON.stringify({channel:'heartbeats',
   events:[{heartbeat_counter:seq}],sequence_num:seq,timestamp:UTC,fixture_padding});
  return Buffer.from(JSON.stringify({connection_id:0,received_utc:UTC,
   local_monotonic_ns:String(seq+1),raw_text,sha256:hash(raw_text)})+'\n');
 };
 const row=make('x'.repeat(size-make('').length));
 assert.equal(row.length,size);
 return row;
}
async function setup(t,extra={}){
 const dir=fs.mkdtempSync(path.join(process.env.RUNNER_TEMP??os.tmpdir(),'d32-stress-'));
 const root=path.join(dir,'scratch');
 let writer;
 t.after(async()=>{if(writer)await writer.abort();fs.rmSync(dir,{recursive:true,force:true});});
 const free=fs.statfsSync(dir,{bigint:true});
 assert.ok(free.bavail*free.bsize>=MIN_FREE,'D32_PREFLIGHT_DISK');
 writer=new CollectorArchiveWriter({root,synthetic:true,quarantine:true,
  chunkBytes:8_000_000,maxFrameBytes:FRAME,maxPendingBytes:QUEUE,
  reserveBytes:RESERVE,archiveBytes:BUDGET,rawBudgetBytes:BUDGET,
  duration:15,sampledFromUtc:UTC,...extra});
 await writer.ready;
 return {writer,root};
}
const manifest=root=>JSON.parse(fs.readFileSync(path.join(root,'manifest.json'),'utf8'));

test('actual writer durably seals exactly 500 MB, rejects the next record',async t=>{
 const {writer,root}=await setup(t);
 const before=process.hrtime.bigint();
 const expected=[];
 let offset=0;
 while(offset<BUDGET){
  const bytes=Math.min(BUDGET-offset,FRAME);
  const data=frame(expected.length,bytes), digest=hash(data);
  const ack=await writer.submit(expected.length,data);
  assert.equal(ack.sha256,digest);
  expected.push({bytes,digest});offset+=bytes;
 }
 const sealed=await writer.sealFixturePrefix();
 assert.equal(sealed.sealedThrough,expected.length-1);
 const m=manifest(root);
 assert.equal(m.messages,56);
 assert.equal(m.resource_telemetry.archived_jsonl_bytes,BUDGET);
 assert.equal(m.ready_for_research,false);
 assert.equal(m.orders_enabled,false);
 assert.equal(m.finished,false);
 assert.equal(m.chunks.length,expected.length);
 let observed=0;
 for(const [i,c] of m.chunks.entries()){
  const bytes=fs.readFileSync(path.join(root,c.file));
  assert.equal(bytes.length,expected[i].bytes);
  assert.equal(c.archive_sha256,expected[i].digest);
  assert.equal(hash(bytes),expected[i].digest);
  assert.equal(c.connection_id,0);
  assert.equal(c.first_sequence,i);
  assert.equal(c.last_sequence,i);
  observed+=bytes.length;
 }
 assert.equal(observed,BUDGET);
 await assert.rejects(writer.submit(expected.length,frame(expected.length,1024)),
  /D8_ARCHIVE_CAP/);
 const cleaned=await writer.abort();
 assert.equal(typeof cleaned,'number');
 assert.equal(writer.snapshot().state,'failed');
 assert.equal(writer.snapshot().pendingRecords,0);
 assert.equal(manifest(root).resource_telemetry.archived_jsonl_bytes,BUDGET);
 assert.equal(manifest(root).messages,56);
 console.log('D32_BYTE_STRESS '+JSON.stringify({synthetic:true,archived_bytes:observed,
  sealed_messages:expected.length,frame_bytes:FRAME,queue_peak:sealed.highWaterRecords,
  elapsed_ms:Number((process.hrtime.bigint()-before)/1_000_000n),
  writer_reaped:typeof cleaned==='number',market_observation_verified:false}));
});

test('one-byte oversized record fails before append and preserves zero records',async t=>{
 const {writer,root}=await setup(t);
 assert.throws(()=>writer.submit(0,frame(0,FRAME+1)),/D8_BAD_RECORD/);
 await writer.abort();
 assert.equal(manifest(root).messages,0);
 assert.equal(writer.snapshot().appendedThrough,-1);
});

test('a stalled worker enforces the real 32 MiB pending-byte ceiling',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {writer,root}=await setup(t,{fault:{kind:'stall',sequence:0,gate}});
 const pending=[];
 try{
  for(let i=0;i<3;i++)pending.push(writer.submit(i,frame(i,8_500_000)));
  const until=Date.now()+1000;
  while(writer.stalledSequence!==0&&Date.now()<until)await delay(5);
  assert.equal(writer.stalledSequence,0);
  assert.equal(writer.snapshot().pendingBytes,25_500_000);
  assert.throws(()=>writer.submit(3,frame(3,8_500_000)),/D8_QUEUE_OVERFLOW/);
  for(const p of pending)await assert.rejects(p,/D8_QUEUE_OVERFLOW/);
 }finally{Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);}
 await writer.abort();
 assert.equal(manifest(root).messages,0);
 assert.equal(writer.snapshot().pendingRecords,0);
 assert.equal(writer.snapshot().highWaterBytes,25_500_000);
});

test('a stalled worker stops at the native 4096-record queue ceiling',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {writer,root}=await setup(t,{fault:{kind:'stall',sequence:0,gate}});
 const pending=[];
 try{
  for(let i=0;i<4096;i++)pending.push(writer.submit(i,frame(i,512)));
  assert.equal(writer.snapshot().pendingRecords,4096);
  assert.equal(writer.snapshot().pendingBytes,4096*512);
  assert.throws(()=>writer.submit(4096,frame(4096,512)),/D8_QUEUE_OVERFLOW/);
  const results=await Promise.allSettled(pending);
  assert.equal(results.length,4096);
  assert.ok(results.every(r=>r.status==='rejected'&&r.reason.message==='D8_QUEUE_OVERFLOW'));
 }finally{Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);}
 await writer.abort();
 assert.equal(manifest(root).messages,0);
 assert.equal(writer.snapshot().pendingRecords,0);
 assert.equal(writer.snapshot().highWaterRecords,4096);
});
