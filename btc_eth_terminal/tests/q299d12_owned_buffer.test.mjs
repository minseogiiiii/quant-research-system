/* D12 exact byte ownership, archive parity, failure and capacity controls. */
import assert from 'node:assert/strict';
import {test} from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {markAsUntransferable} from 'node:worker_threads';
import {setTimeout as delay} from 'node:timers/promises';
import {CollectorArchiveWriter,encodeOwnedArchive} from '../scripts/q299d12_v20_archive_writer.mjs';
const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
const utc='2026-01-01T00:00:00.000Z';
function text(seq,padding=''){
 const raw_text=JSON.stringify({channel:'heartbeats',events:[{heartbeat_counter:seq}],
  sequence_num:seq,timestamp:utc,padding});
 return JSON.stringify({connection_id:0,received_utc:utc,local_monotonic_ns:String(seq+1),
  raw_text,sha256:sha(raw_text)})+'\n';
}
async function setup(t,config={},hooks={}){
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'d12-'));
 const root=path.join(temp,'archive');
 const w=new CollectorArchiveWriter({root,synthetic:true,duration:15,sampledFromUtc:utc,...config},hooks);
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;return {w,root};
}
function final(count){
 return {connection:{id:0,messages:count,last_sequence:count-1,integrity_fault:false,
  state:'DISCONNECTED',started_utc:utc,ended_utc:utc},
  faults:[],finish_reason:'SIGTERM_QUARANTINE',finished_at_utc:utc};
}
function verify(root,expected){
 const m=JSON.parse(fs.readFileSync(path.join(root,'manifest.json')));
 const bytes=Buffer.concat(m.chunks.map(c=>{
  const b=fs.readFileSync(path.join(root,c.file));
  assert.equal(sha(b),c.archive_sha256);
  return b;
 }));
 assert.deepEqual(bytes,Buffer.concat(expected));
 assert.equal(m.messages,expected.length);
 assert.equal(m.resource_telemetry.archived_jsonl_bytes,bytes.length);
 assert.equal(m.adapter_revision,'D12_OWNED_BUFFER');
 assert.equal(m.ready_for_research,false);
 return m;
}
async function stalled(w,seq){
 const end=performance.now()+2000;
 while(w.stalledSequence!==seq&&performance.now()<end)await delay(5);
 assert.equal(w.stalledSequence,seq);
}
test('UTF8, escaped and lone-surrogate byte parity',()=>{
 for(const raw of ['','한글😀','\u0000\n\r\t"\\','\ud800','\udc00','x'.repeat(8192),'x'.repeat(5_199_000)]){
  const s=text(0,raw),b=encodeOwnedArchive(s);
  assert.deepEqual(b,Buffer.from(s));assert.equal(b.byteOffset,0);
  assert.equal(b.buffer.byteLength,b.length);
 }
});
test('owned large record detached, ACK and archive identical; copied path still intact',async t=>{
 const seen=[];
 const {w,root}=await setup(t,{}, {onAppend:b=>seen.push(Buffer.from(b))});
 const originals=[Buffer.from(text(0,'x'.repeat(5_199_000))),Buffer.from(text(1,'한글'))];
 const owned=encodeOwnedArchive(text(0,'x'.repeat(5_199_000))),alias=owned.subarray(0,10);
 const p=w.submitOwned(0,owned);assert.equal(owned.length,0);assert.equal(alias.length,0);
 await p;
 const normal=Buffer.from(originals[1]);await w.submit(1,normal);
 assert.deepEqual(normal,originals[1]);await w.close(final(2));
 assert.deepEqual(seen,originals);verify(root,originals);
});
test('pending bytes are preserved after ownership transfer',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w}=await setup(t,{fault:{kind:'stall',sequence:0,gate}});
 const owned=encodeOwnedArchive(text(0,'x'.repeat(5_199_000))),len=owned.length;
 const p=w.submitOwned(0,owned);await stalled(w,0);
 assert.equal(owned.length,0);assert.equal(w.snapshot().pendingBytes,len);
 assert.equal(w.snapshot().highWaterBytes,len);
 Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);
 await p;assert.equal(w.snapshot().pendingBytes,0);await w.close(final(1));
});
test('byte capacity cannot be bypassed by a detached buffer',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w}=await setup(t,{maxPendingBytes:8_000_000,fault:{kind:'stall',sequence:0,gate}});
 const first=encodeOwnedArchive(text(0,'x'.repeat(5_199_000)));
 const next=encodeOwnedArchive(text(1,'x'.repeat(5_199_000)));
 const p=w.submitOwned(0,first);await stalled(w,0);
 assert.throws(()=>w.submitOwned(1,next),/D8_QUEUE_OVERFLOW/);
 assert.ok(next.length>0);await assert.rejects(p,/D8_QUEUE_OVERFLOW/);
 await w.termination;
});
for(const [name,make] of [
 ['unbranded',()=>Buffer.from(text(0))],
 ['view',()=>encodeOwnedArchive(text(0)).subarray(0)],
 ['marked',()=>{const b=encodeOwnedArchive(text(0));markAsUntransferable(b.buffer);return b;}]
])test(name+' buffer fails closed',async t=>{
 const {w}=await setup(t);assert.throws(()=>w.submitOwned(0,make()),/D8_BUFFER_OWNERSHIP/);
 await w.termination;assert.equal(w.snapshot().appendedThrough,-1);
});
test('detached buffer cannot be resubmitted',async t=>{
 const {w}=await setup(t);const b=encodeOwnedArchive(text(0));
 await w.submitOwned(0,b);
 assert.throws(()=>w.submitOwned(1,b),/D8_BAD_RECORD/);await w.termination;
});
test('partial write still does not deliver owned record ACK',async t=>{
 const seen=[];
 const {w}=await setup(t,{fault:{kind:'partial',sequence:0}},
  {onAppend:b=>seen.push(b)});
 await assert.rejects(w.submitOwned(0,encodeOwnedArchive(text(0))),/D8_PARTIAL_WRITE/);
 await w.termination;assert.deepEqual(seen,[]);
});
