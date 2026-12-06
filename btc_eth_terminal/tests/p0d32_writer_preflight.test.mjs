/* Real native worker startup/seal only; no producer, socket or market path. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {test} from 'node:test';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';

const utc='2026-01-01T00:00:00.000Z';
const MIN_FREE=6988709120n;
const EXACT={
 synthetic:false,quarantine:true,supervisedThirty:true,duration:1800,
 chunkBytes:8_000_000,maxFrameBytes:9_000_000,reserveBytes:4*1024**3,
 rawBudgetBytes:500_000_000,archiveBytes:500_000_000,sampledFromUtc:utc,
};

test('exact native 30-minute writer starts and seals without a socket',async t=>{
 const dir=fs.mkdtempSync(path.join(process.env.RUNNER_TEMP??os.tmpdir(),'d32-no-socket-'));
 const root=path.join(dir,'quarantine');
 const oldSocket=globalThis.WebSocket;
 let opens=0,w;
 globalThis.WebSocket=class ForbiddenSocket {
  constructor(){opens++;throw Error('D32_NO_NETWORK');}
 };
 t.after(async()=>{
  globalThis.WebSocket=oldSocket;
  if(w)await w.abort();
  fs.rmSync(dir,{recursive:true,force:true});
 });
 const {bavail,bsize}=fs.statfsSync(dir,{bigint:true});
 assert.ok(bavail*bsize>=MIN_FREE,'D32_PREFLIGHT_DISK');
 w=new CollectorArchiveWriter({...EXACT,root});
 await w.ready;
 const report=await w.close({
  finish_reason:'SIGTERM_QUARANTINE',ready_start_utc:null,finished_at_utc:utc,
  connection:{id:0,state:'DISCONNECTED',messages:0,last_sequence:null,
   integrity_fault:false,ended_utc:utc},faults:[],
 });
 const m=JSON.parse(fs.readFileSync(path.join(root,'manifest.json'),'utf8'));
 assert.equal(opens,0);
 assert.equal(report.state,'closed');
 assert.equal(report.sealedThrough,-1);
 assert.equal(m.required_duration_seconds,1800);
 assert.equal(m.messages,0);
 assert.equal(m.ready_for_research,false);
 assert.equal(m.orders_enabled,false);
 assert.deepEqual(m.chunks,[]);
});

test('uncapped or ambiguous native writer variants refuse before workspace creation',t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'d32-refusal-'));
 t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 for(const change of [
  {duration:1801},{archiveBytes:500_000_001},{maxFrameBytes:9_000_001},
  {reserveBytes:4*1024**3-1},{synthetic:true},{diagnosticTen:true},
 ]){
  const root=path.join(dir,'absent');
  assert.throws(()=>new CollectorArchiveWriter({...EXACT,...change,root}),
   /P0F4_WRITER_FIXED_SCOPE|D8_BAD_LIMIT/);
  assert.equal(fs.existsSync(root),false);
 }
});
