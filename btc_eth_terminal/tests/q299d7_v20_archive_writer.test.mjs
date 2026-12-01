/* D7 single-epoch synthetic integration contract; no market connection. */
import assert from 'node:assert/strict';
import {test} from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {V20ArchiveWriter} from '../scripts/q299d7_v20_archive_writer.mjs';

const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
const utc='2026-01-01T00:00:00.000Z';
const products=['BTC-USD','ETH-USD'];
function record(seq,pad=0,mono=1000000000+seq){
 const snapshot=seq===0;
 const events=seq===1?[{heartbeat_counter:1}]:products.map((product_id,i)=>({
  product_id,type:snapshot?'snapshot':'update',
  updates:[{side:'bid',price_level:String(100*(i+1)),new_quantity:'2',event_time:utc},
   {side:'offer',price_level:String(100*(i+1)+1),new_quantity:'3',event_time:utc}]
 }));
 const raw_text=JSON.stringify({channel:seq===1?'heartbeats':'l2_data',events,
  sequence_num:seq,timestamp:utc,padding:'x'.repeat(pad)});
 return Buffer.from(JSON.stringify({connection_id:0,received_utc:utc,
  local_monotonic_ns:String(mono),raw_text,sha256:hash(Buffer.from(raw_text))})+'\n');
}
async function setup(t,overrides={},hooks={},archive=null){
 const temp=archive??fs.mkdtempSync(path.join(os.tmpdir(),'q299d7-'));
 const root=path.join(temp,'archive');
 const w=new V20ArchiveWriter({root,synthetic:true,...overrides},hooks);
 t.after(async()=>{await w.abort();if(!archive)fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;return {w,root};
}
const manifest=root=>JSON.parse(fs.readFileSync(path.join(root,'manifest.json')));
async function stalled(w,sequence){
 const end=performance.now()+2000;
 while(w.stalledSequence!==sequence&&performance.now()<end)await delay(5);
 assert.equal(w.stalledSequence,sequence);
}
function verify(root,data){
 const m=manifest(root);
 assert.equal(m.format,'btc_eth_raw_soak_v10');
 assert.equal(m.synthetic_fixture,true);assert.equal(m.ready_for_research,false);
 assert.equal(m.orders_enabled,false);assert.equal(m.executable_alpha_verified,false);
 let cursor=0,rawTotal=0,archiveTotal=0;
 for(const [i,c] of m.chunks.entries()){
  assert.equal(c.file,'chunks/chunk_'+String(i).padStart(5,'0')+'_conn_000.jsonl');
  assert.equal(c.connection_id,0);assert.equal(c.first_sequence,cursor);
  const bytes=fs.readFileSync(path.join(root,c.file));
  assert.equal(hash(bytes),c.archive_sha256);assert.equal(bytes.length,c.archived_line_bytes);
  const lines=bytes.toString().trimEnd().split('\n');
  let raw=0;
  for(const line of lines){
   const e=JSON.parse(line);
   assert.deepEqual(Buffer.from(line+'\n'),data[cursor++]);
   raw+=Buffer.byteLength(e.raw_text);
  }
  assert.equal(c.first_received_utc,utc);assert.equal(c.last_received_utc,utc);
  assert.equal(c.raw_text_bytes,raw);assert.equal(c.messages,lines.length);
  assert.equal(c.last_sequence,cursor-1);rawTotal+=raw;archiveTotal+=bytes.length;
 }
 assert.equal(m.messages,cursor);assert.equal(m.bytes,rawTotal);
 assert.equal(m.resource_telemetry.archived_jsonl_bytes,archiveTotal);
 return cursor;
}
test('v20 exact byte parity, ordered append bridge and durable seal through forced stall',async t=>{
 const evidence=process.env.D7_EVIDENCE_DIR??null;
 const gate=new SharedArrayBuffer(4),seen=[];
 const {w,root}=await setup(t,{fault:{kind:'stall',sequence:2,gate}},
  {onAppend:(bytes,ack)=>seen.push({sequence:ack.sequence,sha256:hash(bytes)})},evidence);
 const data=[record(0),record(1),record(2,5_199_000),record(3,5_199_000),record(4,5_199_000)];
 await w.submit(0,data[0]);await w.submit(1,data[1]);
 const p=w.submit(2,data[2]);await stalled(w,2);
 const q=w.submit(3,data[3]),r=w.submit(4,data[4]);
 assert.equal(w.snapshot().acceptedThrough,4);assert.equal(w.snapshot().appendedThrough,1);
 assert.deepEqual(seen.map(x=>x.sequence),[0,1]);
 Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);
 await Promise.all([p,q,r]);const end=await w.close();
 assert.equal(end.sealedThrough,4);assert.equal(verify(root,data),5);
 assert.deepEqual(seen,data.map((b,sequence)=>({sequence,sha256:hash(b)})));
 if(evidence)fs.writeFileSync(path.join(evidence,'expected.json'),JSON.stringify(seen));
});
test('receiver monotonic regression rejected and not published',async t=>{
 const seen=[];
 const {w,root}=await setup(t,{}, {onAppend:(_,a)=>seen.push(a.sequence)});
 await w.submit(0,record(0));await assert.rejects(w.submit(1,record(1,0,1)),/D7_RECEIVER_CLOCK/);
 await w.termination;assert.deepEqual(seen,[0]);assert.equal(verify(root,[record(0)]),0);
});
test('forged ACK payload hash rejected before hook',async t=>{
 const gate=new SharedArrayBuffer(4),seen=[];
 const {w}=await setup(t,{fault:{kind:'stall',sequence:0,gate}},
  {onAppend:(_,a)=>seen.push(a.sequence)});
 const b=record(0),p=w.submit(0,b);await stalled(w,0);
 w.message({type:'appended',sequence:0,bytes:b.length,sha256:hash(b),
  sealedThrough:-1,payload:new Uint8Array(b.length)});
 await assert.rejects(p,/D7_ACK_MISMATCH/);await w.termination;assert.deepEqual(seen,[]);
});
test('duplicate ACK quarantines before duplicate publication',async t=>{
 const seen=[];
 const {w}=await setup(t,{}, {onAppend:(_,a)=>seen.push(a.sequence)});
 const b=record(0);await w.submit(0,b);
 w.message({type:'appended',sequence:0,bytes:b.length,sha256:hash(b),sealedThrough:-1,payload:b});
 await w.termination;assert.equal(w.snapshot().failure,'D7_ACK_MISMATCH');assert.deepEqual(seen,[0]);
});
test('late ACK is rejected even if interval timer has not yet fired',async t=>{
 const gate=new SharedArrayBuffer(4),seen=[];
 const {w}=await setup(t,{maxPendingMs:1000,fault:{kind:'stall',sequence:0,gate}},
  {onAppend:(_,a)=>seen.push(a.sequence)});
 const b=record(0),p=w.submit(0,b);await stalled(w,0);
 w.pending.get(0).started=performance.now()-2000;
 w.message({type:'appended',sequence:0,bytes:b.length,sha256:hash(b),sealedThrough:-1,payload:b});
 await assert.rejects(p,/D7_PENDING_TIMEOUT/);await w.termination;assert.deepEqual(seen,[]);
});
test('observer hook failure quarantines and rejects append promise',async t=>{
 const failed=[];
 const {w}=await setup(t,{}, {onAppend:()=>{throw Error('hook');},onFailure:x=>failed.push(x)});
 await assert.rejects(w.submit(0,record(0)),/D7_OBSERVER_HOOK/);
 await w.termination;assert.deepEqual(failed,['D7_OBSERVER_HOOK']);
 assert.equal(w.snapshot().appendedThrough,0);
});
test('raw budget enforced independently of archive budget',async t=>{
 const {w,root}=await setup(t,{rawBudgetBytes:1024});
 await assert.rejects(w.submit(0,record(0,2000)),/D7_RAW_CAP/);
 await w.termination;assert.equal(verify(root,[]),0);
});
test('queue overflow cannot publish pending or rejected record',async t=>{
 const gate=new SharedArrayBuffer(4),seen=[];
 const {w,root}=await setup(t,{maxPendingRecords:1,fault:{kind:'stall',sequence:0,gate}},
  {onAppend:(_,a)=>seen.push(a.sequence)});
 const p=w.submit(0,record(0));await stalled(w,0);
 assert.throws(()=>w.submit(1,record(1)),/D7_QUEUE_OVERFLOW/);
 await assert.rejects(p,/D7_QUEUE_OVERFLOW/);await w.termination;
 assert.equal(verify(root,[]),0);assert.deepEqual(seen,[]);
});
test('manifest failure excludes orphan and does not publish failed next record',async t=>{
 const seen=[];
 const {w,root}=await setup(t,{chunkBytes:1024,fault:{kind:'manifest',sequence:1}},
  {onAppend:(_,a)=>seen.push(a.sequence)});
 const data=[record(0,1000),record(1,1000),record(2,1000)];
 await w.submit(0,data[0]);await w.submit(1,data[1]);
 await assert.rejects(w.submit(2,data[2]),/D7_INJECTED_MANIFEST/);
 await w.termination;assert.equal(verify(root,data),1);assert.deepEqual(seen,[0,1]);
 assert.equal(fs.readdirSync(path.join(root,'chunks')).length,2);
});
test('partial write cannot publish or seal damaged record',async t=>{
 const seen=[];
 const {w,root}=await setup(t,{fault:{kind:'partial',sequence:0}},
  {onAppend:(_,a)=>seen.push(a.sequence)});
 await assert.rejects(w.submit(0,record(0)),/D7_PARTIAL_WRITE/);
 await w.termination;assert.equal(verify(root,[]),0);assert.deepEqual(seen,[]);
});
test('synthetic-only restriction',()=>{
 assert.throws(()=>new V20ArchiveWriter({root:'/tmp/never-created',synthetic:false}),/D7_SYNTHETIC_ONLY/);
});
