/* Synthetic only, real filesystem, no market sockets. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {BoundedArchiveWriter} from '../scripts/q299d6_archive_writer.mjs';
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
function record(seq,pad=10){
 const raw_text=JSON.stringify({channel:'l2_data',sequence_num:seq,
  events:[{product_id:'BTC-USD',text:'x'.repeat(pad)}]});
 return Buffer.from(JSON.stringify({connection_id:0,received_utc:'2026-01-01T00:00:00.000Z',
  local_monotonic_ns:String(1000000000+seq),raw_text,sha256:hash(Buffer.from(raw_text))})+'\n');
}
async function setup(t,overrides={}){
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'q299d6-'));
 const root=path.join(temp,'archive');
 const w=new BoundedArchiveWriter({root,synthetic:true,...overrides});
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;return {w,root};
}
function manifest(root){return JSON.parse(fs.readFileSync(path.join(root,'manifest.json')));}
function verify(root,expected){
 const m=manifest(root);assert.equal(m.ready_for_research,false);assert.equal(m.orders_enabled,false);
 let cursor=0;
 for(const chunk of m.chunks){
  const raw=fs.readFileSync(path.join(root,chunk.file));
  assert.equal(hash(raw),chunk.archive_sha256);
  assert.equal(raw.length,chunk.archived_line_bytes);
  assert.equal(chunk.first_sequence,cursor);
  const lines=raw.toString().trimEnd().split('\n');
  assert.equal(lines.length,chunk.messages);
  for(const line of lines){
   const env=JSON.parse(line), wire=JSON.parse(env.raw_text);
   assert.equal(wire.sequence_num,cursor);
   assert.equal(hash(Buffer.from(env.raw_text)),env.sha256);
   assert.deepEqual(Buffer.from(line+'\n'),expected[cursor++]);
  }
  assert.equal(chunk.last_sequence,cursor-1);
 }
 return {count:cursor,finished:m.finished};
}
async function stalled(w,sequence){
 const end=performance.now()+2000;
 while(w.stalledSequence!==sequence&&performance.now()<end)await delay(5);
 assert.equal(w.stalledSequence,sequence);
}
test('three large frames accepted while independent writer stalled; byte-exact ordered seal',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w,root}=await setup(t,{fault:{kind:'stall',sequence:1,gate}});
 const data=[0,1,2].map(n=>record(n,5_199_000));
 const first=await w.submit(0,data[0]);assert.equal(first.sealedThrough,-1);
 const second=w.submit(1,data[1]);await stalled(w,1);
 const third=w.submit(2,data[2]);
 assert.equal(w.snapshot().acceptedThrough,2);
 assert.equal(w.snapshot().appendedThrough,0);
 assert.equal(w.snapshot().sealedThrough,-1);
 assert.equal(w.snapshot().pendingRecords,2);
 Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);
 const acks=await Promise.all([second,third]);
 assert.deepEqual(acks.map(x=>x.sequence),[1,2]);
 assert.deepEqual(acks.map(x=>x.sealedThrough),[0,1]);
 const result=await w.close();assert.equal(result.sealedThrough,2);
 assert.deepEqual(verify(root,data),{count:3,finished:true});
});
test('record cap overflow quarantines and never seals unacknowledged records',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w,root}=await setup(t,{maxPendingRecords:1,fault:{kind:'stall',sequence:0,gate}});
 const pending=w.submit(0,record(0));await stalled(w,0);
 assert.throws(()=>w.submit(1,record(1)),/D6_QUEUE_OVERFLOW/);
 await assert.rejects(pending,/D6_QUEUE_OVERFLOW/);await w.termination;
 assert.equal(w.snapshot().state,'failed');assert.equal(w.snapshot().appendedThrough,-1);
 assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('byte cap fails closed without sending oversized backlog',async t=>{
 const {w,root}=await setup(t,{maxPendingBytes:1024});
 assert.throws(()=>w.submit(0,record(0,2000)),/D6_QUEUE_OVERFLOW/);
 await w.termination;assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('sequence gap is terminal',async t=>{
 const {w,root}=await setup(t);
 assert.throws(()=>w.submit(1,record(1)),/D6_BAD_RECORD/);await w.termination;
 assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('disk reserve rejection uses real statfs',async t=>{
 const {w,root}=await setup(t,{reserveBytes:Number.MAX_SAFE_INTEGER});
 await assert.rejects(w.submit(0,record(0)),/D6_DISK_RESERVE/);await w.termination;
 assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('partial write cannot advance append or seal watermark',async t=>{
 const {w,root}=await setup(t,{fault:{kind:'partial',sequence:0}});
 await assert.rejects(w.submit(0,record(0)),/D6_PARTIAL_WRITE/);await w.termination;
 assert.equal(w.snapshot().appendedThrough,-1);
 assert.deepEqual(verify(root,[]),{count:0,finished:false});
 assert.equal(fs.readdirSync(path.join(root,'chunks')).length,1);
});
for(const kind of ['manifest','fsync'])test(kind+' failure preserves prior sealed prefix',async t=>{
 const {w,root}=await setup(t,{chunkBytes:1024,fault:{kind,sequence:1}});
 const data=[0,1,2].map(n=>record(n,800));
 await w.submit(0,data[0]);await w.submit(1,data[1]);
 await assert.rejects(w.submit(2,data[2]),new RegExp('D6_INJECTED_'+kind.toUpperCase()));
 await w.termination;assert.equal(w.snapshot().sealedThrough,0);
 assert.deepEqual(verify(root,data),{count:1,finished:false});
});
test('unexpected worker exit rejects pending and cannot certify continuity',async t=>{
 const {w,root}=await setup(t,{fault:{kind:'exit',sequence:0}});
 await assert.rejects(w.submit(0,record(0)),/D6_WORKER_EXIT/);
 assert.equal(w.snapshot().state,'failed');
 assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('pending age limit terminates a stalled worker',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w,root}=await setup(t,{maxPendingMs:500,fault:{kind:'stall',sequence:0,gate}});
 await assert.rejects(w.submit(0,record(0)),/D6_PENDING_TIMEOUT/);
 await w.termination;assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('invalid envelope SHA cannot enter archive',async t=>{
 const {w,root}=await setup(t);
 const env=JSON.parse(record(0));env.sha256='0'.repeat(64);
 await assert.rejects(w.submit(0,Buffer.from(JSON.stringify(env)+'\n')),/D6_BAD_ENVELOPE/);
 await w.termination;assert.deepEqual(verify(root,[]),{count:0,finished:false});
});
test('non-synthetic mode rejected',()=>{
 assert.throws(()=>new BoundedArchiveWriter({root:'/tmp/never-opened',synthetic:false}),/D6_SYNTHETIC_ONLY/);
});
