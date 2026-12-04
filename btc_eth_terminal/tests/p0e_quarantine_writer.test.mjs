/* P0-E new writer: same direct barrier assertions on actual port. */
import assert from 'node:assert/strict';
import {test} from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';
import {preserveRejectedRaw} from '../scripts/p0e_rejected_raw.mjs';
const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
const utc='2026-01-01T00:00:00.000Z';
function frame(epoch,sequence,mono){
 const raw_text=JSON.stringify({channel:'heartbeats',events:[{heartbeat_counter:sequence}],
  sequence_num:sequence,timestamp:utc});
 return Buffer.from(JSON.stringify({connection_id:epoch,received_utc:utc,
  local_monotonic_ns:String(mono),raw_text,sha256:sha(raw_text)})+'\n');
}
const connection=(id,count,failed=false)=>({id,messages:count,last_sequence:count?count-1:null,
 integrity_fault:failed,state:failed?'QUARANTINED':'DISCONNECTED',ended_utc:utc});
const fault=id=>({connection_id:id,at_utc:utc,reason:'SOURCE:Error: SEQUENCE_GAP'});
const summary=(id,count,faults,failed=false)=>({connection:connection(id,count,failed),faults,
 finish_reason:'SIGTERM_QUARANTINE',ready_start_utc:null,finished_at_utc:utc});
async function setup(t,config={},hooks={}){
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'d8b-'));
 const root=path.join(temp,'archive'),w=new CollectorArchiveWriter({root,synthetic:true,quarantine:true,duration:15,sampledFromUtc:utc,...config},hooks);
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;return {w,root};
}
async function stalled(w,sequence){
 const deadline=performance.now()+2000;
 while(w.stalledSequence!==sequence&&performance.now()<deadline)await delay(5);
 assert.equal(w.stalledSequence,sequence);
}
const manifest=root=>JSON.parse(fs.readFileSync(path.join(root,'manifest.json')));
function assertPrefix(root,data){
 const m=manifest(root);
 let index=0;
 for(const [i,chunk] of m.chunks.entries()){
  const file='chunks/chunk_'+String(i).padStart(5,'0')+'_conn_'
   +String(chunk.connection_id).padStart(3,'0')+'.jsonl';
  assert.equal(chunk.file,file);
  const bytes=fs.readFileSync(path.join(root,file));
  assert.equal(sha(bytes),chunk.archive_sha256);
  const lines=bytes.toString().trimEnd().split('\n');
  for(const [j,line] of lines.entries()){
   const env=JSON.parse(line);
   assert.equal(env.connection_id,chunk.connection_id);
   assert.equal(JSON.parse(env.raw_text).sequence_num,chunk.first_sequence+j);
   assert.deepEqual(Buffer.from(line+'\n'),data[index++]);
  }
 }
 assert.equal(index,m.messages);
 assert.equal(m.ready_for_research,false);
 return m;
}
test('rotation waits for pending append then opens next epoch with reset wire sequence',async t=>{
 const gate=new SharedArrayBuffer(4),seen=[];
 const {w,root}=await setup(t,{fault:{kind:'stall',sequence:1,gate}},
  {onAppend:(_,ack)=>seen.push(ack.sequence)});
 const data=[frame(0,0,1),frame(0,1,2),frame(1,0,3),frame(1,1,4)];
 await w.submit(0,data[0]);const p=w.submit(1,data[1]);await stalled(w,1);
 const barrier=w.rotate(summary(0,2,[fault(0)],true));
 assert.equal(w.state,'rotating');
 assert.throws(()=>w.submit(2,data[2]),/D8_NOT_OPEN/);
 assert.deepEqual(seen,[0]);assert.equal(w.snapshot().sealedThrough,-1);
 Atomics.store(new Int32Array(gate),0,1);Atomics.notify(new Int32Array(gate),0);
 await p;const rotated=await barrier;
 assert.equal(rotated.sealedThrough,1);assert.equal(w.epoch,1);
 assert.equal(manifest(root).connections[0].messages,2);
 await w.submit(2,data[2]);await w.submit(3,data[3]);
 const result=await w.close(summary(1,2,[fault(0)]));
 assert.equal(result.sealedThrough,3);assert.deepEqual(seen,[0,1,2,3]);
 const m=assertPrefix(root,data);
 assert.equal(m.messages,4);assert.equal(m.connections.length,2);
 assert.equal(m.total_reconnects,1);assert.equal(m.finished,true);
 assert.equal(m.chunks.length,2);assert.deepEqual(m.chunks.map(c=>c.first_sequence),[0,0]);
});
test('forged early rotate acknowledgement cannot open next epoch',async t=>{
 const gate=new SharedArrayBuffer(4);
 const {w,root}=await setup(t,{fault:{kind:'stall',sequence:0,gate}});
 const p=w.submit(0,frame(0,0,1));await stalled(w,0);
 const barrier=w.rotate(summary(0,1,[fault(0)],true));
 w.message({type:'rotated',epoch:0,sealedThrough:0});
 await assert.rejects(p,/D8_PROTOCOL/);await assert.rejects(barrier,/D8_PROTOCOL/);
 await w.termination;assert.equal(w.state,'failed');
 assert.equal(assertPrefix(root,[]).messages,0);
});
test('manifest failure while rotating prevents reconnect',async t=>{
 const {w,root}=await setup(t,{fault:{kind:'manifest',sequence:0}});
 await w.submit(0,frame(0,0,1));
 await assert.rejects(w.rotate(summary(0,1,[fault(0)],true)),/D8_INJECTED_MANIFEST/);
 await w.termination;assert.equal(w.epoch,0);
 assert.equal(assertPrefix(root,[]).connections.length,1);
});
test('old epoch record after barrier is rejected before append hook',async t=>{
 const seen=[];
 const {w,root}=await setup(t,{}, {onAppend:(_,ack)=>seen.push(ack.sequence)});
 const b=frame(0,0,1);await w.submit(0,b);await w.rotate(summary(0,1,[fault(0)],true));
 await assert.rejects(w.submit(1,frame(0,1,2)),/D8_BAD_ENVELOPE/);
 await w.termination;assert.deepEqual(seen,[0]);assert.equal(assertPrefix(root,[b]).messages,1);
});
test('new epoch cannot start with nonzero sequence',async t=>{
 const {w,root}=await setup(t);
 const b=frame(0,0,1);await w.submit(0,b);await w.rotate(summary(0,1,[fault(0)],true));
 await assert.rejects(w.submit(1,frame(1,1,2)),/D8_BAD_ENVELOPE/);
 await w.termination;assert.equal(assertPrefix(root,[b]).messages,1);
});
test('inconsistent epoch summary cannot seal the current tail',async t=>{
 const {w,root}=await setup(t);
 await w.submit(0,frame(0,0,1));
 await assert.rejects(w.rotate(summary(0,2,[fault(0)],true)),/D8_FINAL_CONTRACT/);
 await w.termination;assert.equal(assertPrefix(root,[]).messages,0);
});

test('raw forensic limit and reserve deny retention without silent promotion',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'p0e-forensic-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const raw='{"invalid":"wire"}';
 const a=preserveRejectedRaw(root,0,raw,{reserveBytes:0,remainingBytes:0});
 assert.equal(a.status,'LIMIT');
 assert.equal(a.raw_sha256,sha(raw));
 assert.equal(a.retained_bytes,0);
 const b=preserveRejectedRaw(root,0,raw,{reserveBytes:Number.MAX_SAFE_INTEGER,remainingBytes:1000});
 assert.equal(b.status,'DISK_RESERVE');
 assert.equal(b.retained_bytes,0);
 assert.deepEqual(fs.readdirSync(root),[]);
 const c=preserveRejectedRaw(root,0,raw,{reserveBytes:0,remainingBytes:1000});
 assert.equal(c.status,'RETAINED');
 assert.equal(sha(fs.readFileSync(path.join(root,c.file))),c.raw_sha256);
 assert.equal(fs.statSync(path.join(root,c.file)).mode&0o077,0);
});
test('production-intent port cannot enable long capture or injected real fault',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'p0e-bound-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const config={root:path.join(root,'archive'),synthetic:false,quarantine:true,
  sampledFromUtc:utc,duration:181};
 assert.throws(()=>new CollectorArchiveWriter(config),/P0E_REAL_PREFLIGHT_BOUND/);
 assert.throws(()=>new CollectorArchiveWriter({...config,duration:15,
  fault:{kind:'exit',sequence:0}}),/P0E_REAL_PREFLIGHT_BOUND/);
 assert.deepEqual(fs.readdirSync(root),[]);
});
