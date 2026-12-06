/* An owned process fixture with a real writer, but no receiver/network. */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';

const [dir,mode]=process.argv.slice(2);
if(process.env.P0D32_SYNTHETIC_ONLY!=='1'||!path.isAbsolute(dir)||!['normal','ignore','rss-load'].includes(mode)){
 throw Error('D32_SYNTHETIC_ONLY');
}
const root=path.join(dir,'archive'), utc='2026-01-01T00:00:00.000Z';
const hash=x=>crypto.createHash('sha256').update(x).digest('hex');
const writer=new CollectorArchiveWriter({root,synthetic:true,quarantine:true,
 duration:15,sampledFromUtc:utc});
let timer, rssPressure;
if(mode==='rss-load'){
 // Fixed synthetic load: touch every page once; no endpoint or user-sized input.
 process.once('SIGUSR2',()=>{rssPressure=Buffer.alloc(520*1024**2,0xA5);});
}

if(mode==='ignore')process.on('SIGTERM',()=>{});
else process.on('SIGTERM',async()=>{
 clearInterval(timer);
 if(mode==='rss-load'&&rssPressure?.[0]!==0xA5)process.exitCode=4;
 try{await writer.close({connection:{id:0,state:'DISCONNECTED',messages:2,last_sequence:1,
    integrity_fault:false},faults:[],finish_reason:'SIGTERM_QUARANTINE',
    ready_start_utc:null,finished_at_utc:utc});}
 catch{await writer.abort();process.exitCode=3;}
});
await writer.ready;
for(const [seq,product_id] of ['BTC-USD','ETH-USD'].entries()){
 const raw_text=JSON.stringify({channel:'l2_data',sequence_num:seq,timestamp:utc,events:[
  {product_id,type:'snapshot',updates:[{side:'bid',price_level:'100',new_quantity:'1'}]}
 ]});
 await writer.submit(seq,Buffer.from(JSON.stringify({connection_id:0,received_utc:utc,
  local_monotonic_ns:String(seq+1),raw_text,sha256:hash(raw_text)})+'\n'));
}
const sealed=await writer.sealFixturePrefix();
const pin=hash(fs.readFileSync(path.join(root,'manifest.json')));
fs.writeFileSync(path.join(dir,'receipt.tmp'),
 JSON.stringify({through:sealed.sealedThrough,manifest_sha:pin}),{flag:'wx',mode:0o600});
fs.renameSync(path.join(dir,'receipt.tmp'),path.join(dir,'receipt.json'));
timer=setInterval(()=>{},100);
