/* Original prototype informed by Kafka, NATS, Node and SQLite design contracts.
 * Synthetic only. No live feed, observer, research admission or order path.
 * "appended" means a complete synchronous write, NOT a durable seal.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';

const MiB=1024*1024;
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const need=(ok,reason)=>{if(!ok)throw Error(reason);};
const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
const reason=e=>/^D6_[A-Z_]+$/.test(e?.message??'')?e.message:'D6_STORAGE_ERROR';
function syncDir(dir){
 const fd=fs.openSync(dir,fs.constants.O_RDONLY);
 try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
}
function writeAll(fd,bytes){
 need(fs.writeSync(fd,bytes)===bytes.length,'D6_PARTIAL_WRITE');
}
function options(o){
 need(o?.synthetic===true&&typeof o.root==='string'&&path.isAbsolute(o.root),'D6_SYNTHETIC_ONLY');
 const v={root:o.root,synthetic:true,chunkBytes:o.chunkBytes??8_000_000,
  maxFrameBytes:o.maxFrameBytes??9_000_000,maxPendingBytes:o.maxPendingBytes??32*MiB,
  maxPendingRecords:o.maxPendingRecords??4096,maxPendingMs:o.maxPendingMs??3000,
  reserveBytes:o.reserveBytes??4*MiB,archiveBytes:o.archiveBytes??512*MiB,
  fault:o.fault??null};
 for(const [key,min,max] of [
  ['chunkBytes',1024,8_000_000],['maxFrameBytes',1024,9_000_000],
  ['maxPendingBytes',1024,64*MiB],['maxPendingRecords',1,8192],
  ['maxPendingMs',50,10000],['reserveBytes',0,Number.MAX_SAFE_INTEGER],
  ['archiveBytes',1024,2**40]
 ])need(integer(v[key],min,max),'D6_BAD_LIMIT');
 if(v.fault!==null){
  need(integer(v.fault.sequence,0,1_000_000)&&
   ['stall','partial','manifest','fsync','exit'].includes(v.fault.kind),'D6_BAD_FAULT');
  if(v.fault.kind==='stall')need(v.fault.gate instanceof SharedArrayBuffer&&
   v.fault.gate.byteLength===4,'D6_BAD_GATE');
 }
 return v;
}

export class BoundedArchiveWriter {
 constructor(config){
  this.config=options(config);
  this.state='starting';this.pending=new Map();this.pendingBytes=0;
  this.highWaterBytes=0;this.highWaterRecords=0;this.next=0;
  this.appendedThrough=-1;this.sealedThrough=-1;this.finished=false;
  this.ready=new Promise((resolve,reject)=>{this.readyResolve=resolve;this.readyReject=reject;});
  this.done=new Promise((resolve,reject)=>{this.doneResolve=resolve;this.doneReject=reject;});
  // Failure can precede caller attachment; still reject the exposed promises.
  this.ready.catch(()=>{});this.done.catch(()=>{});
  this.worker=new Worker(new URL(import.meta.url),{workerData:this.config});
  this.worker.on('message',m=>this.message(m));
  this.worker.on('error',()=>this.fail('D6_WORKER_ERROR'));
  this.worker.on('exit',code=>{
   if(this.state==='closing'&&this.finished&&code===0){
    this.state='closed';clearInterval(this.timer);this.doneResolve(this.snapshot());
   }else if(this.state!=='failed')this.fail('D6_WORKER_EXIT');
  });
  this.started=performance.now();this.closeStarted=null;
  this.timer=setInterval(()=>{
   const now=performance.now(), first=this.pending.values().next().value;
   if((this.state==='starting'&&now-this.started>this.config.maxPendingMs)||
      (first&&now-first.started>this.config.maxPendingMs)||
      (this.state==='closing'&&now-this.closeStarted>this.config.maxPendingMs))
    this.fail('D6_PENDING_TIMEOUT');
  },Math.min(25,this.config.maxPendingMs/4));
 }
 snapshot(){return {state:this.state,acceptedThrough:this.next-1,
  appendedThrough:this.appendedThrough,sealedThrough:this.sealedThrough,
  pendingBytes:this.pendingBytes,pendingRecords:this.pending.size,
  highWaterBytes:this.highWaterBytes,highWaterRecords:this.highWaterRecords,
  failure:this.failure??null,synthetic:true,ready_for_research:false};}
 fail(code){
  if(['failed','closed'].includes(this.state))return;
  this.state='failed';this.failure=code;clearInterval(this.timer);
  const error=Error(code);
  for(const item of this.pending.values())item.reject(error);
  this.pending.clear();this.pendingBytes=0;
  this.readyReject(error);this.doneReject(error);
  this.termination=this.worker.terminate().catch(()=>{});
 }
 abort(){this.fail('D6_ABORTED');return this.termination??Promise.resolve();}
 message(m){
  if(this.state==='failed'||this.state==='closed')return;
  if(m?.type==='fault'){this.fail(reason(Error(m.reason)));return;}
  if(m?.type==='ready'&&this.state==='starting'){
   this.state='open';this.readyResolve();return;
  }
  if(m?.type==='stalled'&&this.config.fault?.kind==='stall'&&
   m.sequence===this.config.fault.sequence){
   this.stalledSequence=m.sequence;return;
  }
  if(m?.type==='appended'&&['open','closing'].includes(this.state)){
   const item=this.pending.get(m.sequence);
   if(!item||m.sequence!==this.appendedThrough+1||m.bytes!==item.bytes||
      m.sha256!==item.sha256||!integer(m.sealedThrough,this.sealedThrough,m.sequence-1)){
    this.fail('D6_ACK_MISMATCH');return;
   }
   this.pending.delete(m.sequence);this.pendingBytes-=item.bytes;
   this.appendedThrough=m.sequence;this.sealedThrough=m.sealedThrough;
   item.resolve({sequence:m.sequence,sha256:m.sha256,appended:true,
    sealedThrough:m.sealedThrough});
   return;
  }
  if(m?.type==='finished'&&this.state==='closing'&&!this.finished&&
   this.pending.size===0&&m.sealedThrough===this.next-1&&
   this.appendedThrough===m.sealedThrough){
   this.sealedThrough=m.sealedThrough;this.finished=true;return;
  }
  this.fail('D6_PROTOCOL');
 }
 submit(sequence,bytes){
  need(this.state==='open','D6_NOT_OPEN');
  const invalid=!integer(sequence,0,Number.MAX_SAFE_INTEGER)||sequence!==this.next||
   !Buffer.isBuffer(bytes)||bytes.length===0||bytes.length>this.config.maxFrameBytes;
  if(invalid){this.fail('D6_BAD_RECORD');throw Error('D6_BAD_RECORD');}
  if(this.pending.size>=this.config.maxPendingRecords||
     this.pendingBytes+bytes.length>this.config.maxPendingBytes){
   this.fail('D6_QUEUE_OVERFLOW');throw Error('D6_QUEUE_OVERFLOW');
  }
  const copy=Uint8Array.from(bytes), digest=hash(copy);
  const promise=new Promise((resolve,reject)=>{
   this.pending.set(sequence,{resolve,reject,bytes:copy.byteLength,
    sha256:digest,started:performance.now()});
  });
  promise.catch(()=>{});
  this.pendingBytes+=copy.byteLength;this.next++;
  this.highWaterBytes=Math.max(this.highWaterBytes,this.pendingBytes);
  this.highWaterRecords=Math.max(this.highWaterRecords,this.pending.size);
  try{this.worker.postMessage({type:'append',sequence,bytes:copy},[copy.buffer]);}
  catch{this.fail('D6_POST_MESSAGE');}
  return promise;
 }
 close(){
  if(this.state!=='open')return Promise.reject(Error('D6_NOT_OPEN'));
  this.state='closing';this.closeStarted=performance.now();
  try{this.worker.postMessage({type:'finish'});}catch{this.fail('D6_POST_MESSAGE');}
  return this.done;
 }
}

function writer(o){
 const root=o.root,chunksDir=path.join(root,'chunks'),manifestPath=path.join(root,'manifest.json');
 let fd=null,chunk=null,seq=0,totalBytes=0,sealedThrough=-1,failed=false;
 const manifest={schema:'q299d6_synthetic_writer_v1',synthetic_fixture:true,
  ready_for_research:false,orders_enabled:false,finished:false,chunks:[]};
 function fault(kind,sequence){return o.fault?.kind===kind&&o.fault.sequence===sequence;}
 function persist(){
  const tmp=manifestPath+'.tmp',handle=fs.openSync(tmp,'wx',0o600);
  try{writeAll(handle,Buffer.from(JSON.stringify(manifest)+'\n'));fs.fsyncSync(handle);}
  finally{fs.closeSync(handle);}
  fs.renameSync(tmp,manifestPath);syncDir(root);
 }
 function seal(){
  if(fd===null)return;
  if(fault('fsync',chunk.last))throw Error('D6_INJECTED_FSYNC');
  fs.fsyncSync(fd);fs.closeSync(fd);fd=null;
  fs.renameSync(chunk.partial,chunk.final);syncDir(chunksDir);
  if(fault('manifest',chunk.last))throw Error('D6_INJECTED_MANIFEST');
  manifest.chunks.push({file:path.relative(root,chunk.final),first_sequence:chunk.first,
   last_sequence:chunk.last,messages:chunk.count,archived_line_bytes:chunk.size,
   archive_sha256:chunk.digest.digest('hex')});
  persist();sealedThrough=chunk.last;chunk=null;
 }
 function open(sequence){
  const final=path.join(chunksDir,'chunk_'+String(manifest.chunks.length).padStart(5,'0')+'.jsonl');
  const partial=final+'.partial';fd=fs.openSync(partial,'wx',0o600);
  chunk={final,partial,first:sequence,last:sequence,count:0,size:0,
   digest:crypto.createHash('sha256')};
 }
 function append(m){
  need(m.sequence===seq&&m.bytes instanceof Uint8Array&&
   integer(m.bytes.byteLength,1,o.maxFrameBytes),'D6_BAD_RECORD');
  const bytes=Buffer.from(m.bytes.buffer,m.bytes.byteOffset,m.bytes.byteLength);
  need(bytes[bytes.length-1]===10&&bytes.indexOf(10)===bytes.length-1,'D6_BAD_ENVELOPE');
  const env=JSON.parse(bytes.toString('utf8')), wire=JSON.parse(env.raw_text);
  need(env.connection_id===0&&wire.sequence_num===seq&&
   typeof env.local_monotonic_ns==='string'&&/^[0-9]{1,20}$/.test(env.local_monotonic_ns)&&
   typeof env.received_utc==='string'&&Number.isFinite(Date.parse(env.received_utc))&&
   typeof env.raw_text==='string'&&hash(Buffer.from(env.raw_text))===env.sha256,
   'D6_BAD_ENVELOPE');
  need(totalBytes+bytes.length<=o.archiveBytes,'D6_ARCHIVE_CAP');
  const stat=fs.statfsSync(root,{bigint:true});
  need(stat.bavail*stat.bsize>=BigInt(o.reserveBytes)+BigInt(bytes.length),'D6_DISK_RESERVE');
  if(fault('stall',seq)){
   parentPort.postMessage({type:'stalled',sequence:seq});
   Atomics.wait(new Int32Array(o.fault.gate),0,0,15000);
  }
  if(fault('exit',seq))process.exit(72);
  if(chunk&&chunk.count&&chunk.size+bytes.length>o.chunkBytes)seal();
  if(fd===null)open(seq);
  if(fault('partial',seq)){
   fs.writeSync(fd,bytes.subarray(0,Math.floor(bytes.length/2)));
   throw Error('D6_PARTIAL_WRITE');
  }
  writeAll(fd,bytes);chunk.digest.update(bytes);chunk.size+=bytes.length;
  chunk.count++;chunk.last=seq;totalBytes+=bytes.length;
  parentPort.postMessage({type:'appended',sequence:seq,bytes:bytes.length,
   sha256:hash(bytes),sealedThrough});seq++;
 }
 function fail(e){
  if(failed)return;failed=true;
  if(fd!==null){try{fs.closeSync(fd);}catch{}fd=null;}
  parentPort.postMessage({type:'fault',reason:reason(e)});parentPort.close();
 }
 try{
  fs.mkdirSync(root,{mode:0o700});fs.mkdirSync(chunksDir,{mode:0o700});
  syncDir(root);persist();parentPort.postMessage({type:'ready'});
  parentPort.on('message',m=>{
   if(failed)return;
   try{
    if(m.type==='append')append(m);
    else if(m.type==='finish'){
     seal();manifest.finished=true;persist();
     parentPort.postMessage({type:'finished',sealedThrough});parentPort.close();
    }else throw Error('D6_PROTOCOL');
   }catch(e){fail(e);}
  });
 }catch(e){fail(e);}
}
if(!isMainThread)writer(options(workerData));
