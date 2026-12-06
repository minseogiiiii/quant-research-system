/* Only this fixture may open a single loopback socket; no market code. */
import crypto from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import {CollectorArchiveWriter} from '../scripts/p0e_quarantine_archive_writer.mjs';

const [dir,portText]=process.argv.slice(2),port=Number(portText);
if(process.env.P0D32_SYNTHETIC_ONLY!=='1'||!path.isAbsolute(dir)||
   !Number.isInteger(port)||port<1||port>65535)throw Error('D32_FIXTURE_ONLY');
const root=path.join(dir,'archive'), utc='2026-01-01T00:00:00.000Z';
const sha=x=>crypto.createHash('sha256').update(x).digest('hex');
const writer=new CollectorArchiveWriter({root,synthetic:true,quarantine:true,
 duration:15,sampledFromUtc:utc});
let socket, stopping=false,seq=0;
process.once('SIGTERM',()=>{stopping=true;socket?.destroy();});
try{
 await writer.ready;
 socket=net.createConnection({host:'127.0.0.1',port,highWaterMark:4096});
 let buffer='';
 try{
  for await (const block of socket.setEncoding('utf8')){
   if(stopping)break;
   buffer+=block;
   if(Buffer.byteLength(buffer)>4096)throw Error('D32_LOOPBACK_BOUND');
   let cut;
   while(!stopping&&(cut=buffer.indexOf('\n'))!==-1){
    const raw_text=buffer.slice(0,cut);buffer=buffer.slice(cut+1);
    if(seq>=128||JSON.parse(raw_text).sequence_num!==seq)
     throw Error('D32_FIXTURE_SEQUENCE');
    const row=Buffer.from(JSON.stringify({connection_id:0,received_utc:utc,
     local_monotonic_ns:String(process.hrtime.bigint()),raw_text,sha256:sha(raw_text)})+'\n');
    const ack=await writer.submit(seq,row);
    let pin=null;
    if(seq===1){
     const b=await writer.sealFixturePrefix();
     if(b.sealedThrough!==1)throw Error('D32_FIXTURE_SEAL');
     pin=sha(fs.readFileSync(path.join(root,'manifest.json')));
    }
    socket.write(JSON.stringify({seq:seq++,encoded:row.length,pin,
     peak_queue:writer.snapshot().highWaterRecords,rss:process.memoryUsage.rss(),
     ack_sha:ack.sha256})+'\n');
   }
  }
 }catch(err){
  // destroy() can interrupt the iterator. Ignore only that exact error
  // after an explicit shutdown fence, then seal all acknowledged records.
  if(!stopping||err?.code!=='ERR_STREAM_PREMATURE_CLOSE')throw err;
 }
 if(!stopping)throw Error('D32_FIXTURE_UNEXPECTED_EOF');
 await writer.close({connection:{id:0,state:'DISCONNECTED',messages:seq,last_sequence:seq-1,
   integrity_fault:false},faults:[],finish_reason:'SIGTERM_QUARANTINE',
   ready_start_utc:null,finished_at_utc:utc});
}catch(err){
 await writer.abort();
 socket?.destroy();
 throw err;
}
