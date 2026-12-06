/* Real Node writer + independent Python replay; no receiver or network. */
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import {execFileSync} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {test} from 'node:test';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';

const UTC='2026-01-01T00:00:00.000Z';
const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
const options={quarantine:true,synthetic:true,duration:15,sampledFromUtc:UTC};
function read(root){return fs.readFileSync(path.join(root,'manifest.json'));}
function proof(root,through,pin=sha(read(root))){
 const code='import sys; from p0d32_fixture_ready import has_fixture_ready_prefix; '
   +'print(int(has_fixture_ready_prefix(sys.argv[1],sys.argv[2],int(sys.argv[3]))))';
 return execFileSync('python',['-I','-c',
  'import sys;sys.path[:0]=[sys.argv.pop(1),sys.argv.pop(1)];'+code,
  path.resolve('btc_eth_terminal/scripts'),path.resolve('btc_eth_terminal/backend'),
  root,pin,String(through)],
 {encoding:'utf8',timeout:3000}).trim()==='1';
}
function row(seq,product,type='snapshot'){
 const raw_text=JSON.stringify({channel:'l2_data',events:[{product_id:product,type,
   updates:[{side:'bid',price_level:'100',new_quantity:'1',event_time:UTC}]}],
   sequence_num:seq,timestamp:UTC});
 return Buffer.from(JSON.stringify({connection_id:0,received_utc:UTC,
  local_monotonic_ns:String(seq+1),raw_text,sha256:sha(raw_text)})+'\n');
}

test('seal same-epoch dual snapshots only; reject ACK-only and tampered bytes',async t=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'d32-ready-'));
 const root=path.join(temp,'archive'),w=new CollectorArchiveWriter({...options,root});
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;
 await assert.rejects(w.sealFixturePrefix(),/D32_FIXTURE_SEAL_ONLY/);
 await w.submit(0,row(0,'BTC-USD'));
 assert.equal(proof(root,0),false);
 const first=await w.sealFixturePrefix();
 assert.equal(first.sealedThrough,0);
 assert.equal(proof(root,0),false);
 const accepted=await w.submit(1,row(1,'ETH-USD'));
 assert.equal(accepted.sealedThrough,0);
 assert.equal(proof(root,1),false);
 const both=await w.sealFixturePrefix();
 assert.equal(both.sealedThrough,1);
 assert.equal(w.epoch,0);
 assert.equal(proof(root,1),true);
 assert.equal(proof(root,1,'0'.repeat(64)),false);
 await assert.rejects(w.sealFixturePrefix(),/D32_FIXTURE_SEAL_ONLY/);
 const chunk=path.join(root,JSON.parse(read(root)).chunks[1].file);
 const good=fs.readFileSync(chunk);
 fs.writeFileSync(chunk,Buffer.concat([good,Buffer.from('x')]));
 assert.equal(proof(root,1),false);
 fs.writeFileSync(chunk,good);
 await w.submit(2,row(2,'ETH-USD','update'));
 await w.close({connection:{id:0,messages:3,last_sequence:2,state:'DISCONNECTED',
   integrity_fault:false},faults:[],finish_reason:'SIGTERM_QUARANTINE',
   ready_start_utc:null,finished_at_utc:UTC});
 const final=JSON.parse(read(root));
 assert.equal(final.connections.length,1);
 assert.equal(final.total_reconnects,0);
 assert.deepEqual(final.chunks.map(c=>[c.connection_id,c.first_sequence,c.last_sequence]),
   [[0,0,0],[0,1,1],[0,2,2]]);
 assert.equal(proof(root,2),false);
});

test('the barrier refuses native non-fixture writer even with an append ACK',async t=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'d32-native-refuse-'));
 const root=path.join(temp,'archive'),w=new CollectorArchiveWriter({
  ...options,synthetic:false,root});
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;
 await w.submit(0,row(0,'BTC-USD'));
 await assert.rejects(w.sealFixturePrefix(),/D32_FIXTURE_SEAL_ONLY/);
 assert.equal(JSON.parse(read(root)).messages,0);
});

test('an injected fsync failure cannot issue readiness or reopen the writer',async t=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'d32-fsync-'));
 const root=path.join(temp,'archive'),w=new CollectorArchiveWriter({
  ...options,root,fault:{kind:'fsync',sequence:1}});
 t.after(async()=>{await w.abort();fs.rmSync(temp,{recursive:true,force:true});});
 await w.ready;
 await w.submit(0,row(0,'BTC-USD'));
 await w.submit(1,row(1,'ETH-USD'));
 await assert.rejects(w.sealFixturePrefix(),/D8_INJECTED_FSYNC/);
 assert.equal(w.state,'failed');
 assert.equal(proof(root,1),false);
 assert.throws(()=>w.submit(2,row(2,'ETH-USD','update')),/D8_NOT_OPEN/);
});
