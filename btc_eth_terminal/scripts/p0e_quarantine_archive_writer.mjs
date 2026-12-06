/* P0-E quarantine port of D10, supports explicit bounded real preflight only.
 * Always nonadmitted, even on clean termination.
 * Derived from the independently tested D6 worker, no live feed or orders.
 * Append ACK is NOT a durable seal; only manifest-sealed chunks are replayable.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';

const MiB=1024*1024;
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const need=(ok,reason)=>{if(!ok)throw Error(reason);};
const integer=(n,min,max)=>Number.isSafeInteger(n)&&n>=min&&n<=max;
const reason=e=>/^D8_[A-Z_]+$/.test(e?.message??'')?e.message:'D8_STORAGE_ERROR';
function syncDir(dir){
 const fd=fs.openSync(dir,fs.constants.O_RDONLY);
 try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}
}
function writeAll(fd,bytes){
 need(fs.writeSync(fd,bytes)===bytes.length,'D8_PARTIAL_WRITE');
}
function options(o){
 need(o?.quarantine===true&&typeof o.synthetic==='boolean'&&typeof o.root==='string'&&
  path.isAbsolute(o.root),'P0E_QUARANTINE_ONLY');
 const v={root:o.root,synthetic:o.synthetic,quarantine:true,chunkBytes:o.chunkBytes??8_000_000,
  maxFrameBytes:o.maxFrameBytes??9_000_000,maxPendingBytes:o.maxPendingBytes??32*MiB,
  maxPendingRecords:o.maxPendingRecords??4096,maxPendingMs:o.maxPendingMs??3000,
  reserveBytes:o.reserveBytes??4*MiB,archiveBytes:o.archiveBytes??512*MiB,
  rawBudgetBytes:o.rawBudgetBytes??256*MiB,fault:o.fault??null,
  duration:o.duration,sampledFromUtc:o.sampledFromUtc,supervisedThirty:o.supervisedThirty??false,diagnosticTen:o.diagnosticTen??false};
 for(const [key,min,max] of [
  ['chunkBytes',1024,8_000_000],['maxFrameBytes',1024,18_000_000],
  ['maxPendingBytes',1024,64*MiB],['maxPendingRecords',1,8192],
  ['maxPendingMs',50,10000],['reserveBytes',0,Number.MAX_SAFE_INTEGER],
  ['archiveBytes',1024,80*10**9],['rawBudgetBytes',1024,60*10**9],['duration',15,259200]
 ])need(integer(v[key],min,max),'D8_BAD_LIMIT');
 need(v.rawBudgetBytes<=v.archiveBytes&&typeof v.sampledFromUtc==='string'&&
  Number.isFinite(Date.parse(v.sampledFromUtc)),'D8_BAD_LIMIT');
 need(typeof v.supervisedThirty==='boolean'&&typeof v.diagnosticTen==='boolean'&&
  !(v.diagnosticTen&&v.supervisedThirty),'D8_BAD_LIMIT');
 if(v.supervisedThirty)need(!v.synthetic&&v.duration===1800&&v.fault===null&&
  v.maxFrameBytes===9_000_000&&v.rawBudgetBytes===500_000_000&&v.archiveBytes===500_000_000&&
  v.reserveBytes===4*1024**3&&v.chunkBytes===8_000_000,'P0F4_WRITER_FIXED_SCOPE');
 else if(v.diagnosticTen)need(!v.synthetic&&v.duration===560&&v.fault===null&&
  v.maxFrameBytes===9_000_000&&v.rawBudgetBytes===120_000_000&&v.archiveBytes===120_000_000&&
  v.reserveBytes===4*1024**3&&v.chunkBytes===8_000_000,'P0D10_WRITER_FIXED_SCOPE');
 else if(!v.synthetic)need(v.duration<=180&&v.fault===null,'P0E_REAL_PREFLIGHT_BOUND');
 if(v.fault!==null){
  need(integer(v.fault.sequence,0,1_000_000)&&
   ['stall','partial','manifest','fsync','exit'].includes(v.fault.kind),'D8_BAD_FAULT');
  if(v.fault.kind==='stall')need(v.fault.gate instanceof SharedArrayBuffer&&
   v.fault.gate.byteLength===4,'D8_BAD_GATE');
 }
 return v;
}

export class CollectorArchiveWriter {
 constructor(config,{onAppend=()=>{},onFailure=()=>{}}={}){
  this.config=options(config);
  need(typeof onAppend==='function'&&typeof onFailure==='function','D8_BAD_HOOK');
  this.onAppend=onAppend;this.onFailure=onFailure;
  this.state='starting';this.pending=new Map();this.pendingBytes=0;
  this.highWaterBytes=0;this.highWaterRecords=0;this.next=0;
  this.appendedThrough=-1;this.sealedThrough=-1;this.finished=false;this.epoch=0;this.barrier=null;
  this.ready=new Promise((resolve,reject)=>{this.readyResolve=resolve;this.readyReject=reject;});
  this.done=new Promise((resolve,reject)=>{this.doneResolve=resolve;this.doneReject=reject;});
  // Failure can precede caller attachment; still reject the exposed promises.
  this.ready.catch(()=>{});this.done.catch(()=>{});
  this.worker=new Worker(new URL(import.meta.url),{workerData:this.config,execArgv:[]});
  this.worker.on('message',m=>this.message(m));
  this.worker.on('error',()=>this.fail('D8_WORKER_ERROR'));
  this.worker.on('exit',code=>{
   if(this.state==='closing'&&this.finished&&code===0){
    this.state='closed';clearInterval(this.timer);this.doneResolve(this.snapshot());
   }else if(this.state!=='failed')this.fail('D8_WORKER_EXIT');
  });
  this.started=performance.now();this.closeStarted=null;
  this.timer=setInterval(()=>this.checkDeadline(),Math.min(25,this.config.maxPendingMs/4));
 }
 checkDeadline(){
  const now=performance.now(),first=this.pending.values().next().value;
  if((this.state==='starting'&&now-this.started>=this.config.maxPendingMs)||
     (first&&now-first.started>=this.config.maxPendingMs)||
     (['closing','rotating','fixture-sealing'].includes(this.state)&&now-this.closeStarted>=this.config.maxPendingMs)){
   this.fail('D8_PENDING_TIMEOUT');return false;
  }
  return !['failed','closed'].includes(this.state);
 }
 snapshot(){return {state:this.state,acceptedThrough:this.next-1,
  appendedThrough:this.appendedThrough,sealedThrough:this.sealedThrough,
  pendingBytes:this.pendingBytes,pendingRecords:this.pending.size,
  highWaterBytes:this.highWaterBytes,highWaterRecords:this.highWaterRecords,
  failure:this.failure??null,synthetic:this.config.synthetic,production_admission:false,ready_for_research:false};}
 fail(code){
  if(['failed','closed'].includes(this.state))return;
  this.state='failed';this.failure=code;clearInterval(this.timer);
  const error=Error(code);
  for(const item of this.pending.values())item.reject(error);
  this.pending.clear();this.pendingBytes=0;
  this.readyReject(error);this.doneReject(error);this.barrier?.reject(error);this.barrier=null;
  this.termination=this.worker.terminate().catch(()=>{});
  try{this.onFailure(code);}catch{/* failure remains terminal */}
 }
 abort(){this.fail('D8_ABORTED');return this.termination??Promise.resolve();}
 message(m){
  if(!this.checkDeadline())return;
  if(m?.type==='fault'){this.fail(reason(Error(m.reason)));return;}
  if(m?.type==='ready'&&this.state==='starting'){
   this.state='open';this.readyResolve();return;
  }
  if(m?.type==='stalled'&&this.config.fault?.kind==='stall'&&
   m.sequence===this.config.fault.sequence){
   this.stalledSequence=m.sequence;return;
  }
  if(m?.type==='appended'&&['open','closing','rotating','fixture-sealing'].includes(this.state)){
   const item=this.pending.get(m.sequence);
   if(!item||m.sequence!==this.appendedThrough+1||m.bytes!==item.bytes||
      m.sha256!==item.sha256||!(m.payload instanceof Uint8Array)||
      m.payload.byteLength!==item.bytes||hash(m.payload)!==item.sha256||
      !integer(m.sealedThrough,this.sealedThrough,m.sequence-1)){
    this.fail('D8_ACK_MISMATCH');return;
   }
   this.pending.delete(m.sequence);this.pendingBytes-=item.bytes;
   this.appendedThrough=m.sequence;this.sealedThrough=m.sealedThrough;
   const ack={sequence:m.sequence,sha256:m.sha256,appended:true,sealedThrough:m.sealedThrough};
   // This synchronous hook is the only bridge to downstream observation.
   // No ACK is delivered from a failed or expired writer.
   try{this.onAppend(Buffer.from(m.payload.buffer,m.payload.byteOffset,m.payload.byteLength),ack);}
   catch{item.reject(Error('D8_OBSERVER_HOOK'));this.fail('D8_OBSERVER_HOOK');return;}
   item.resolve(ack);
   return;
  }
  if(m?.type==='fixture-sealed'&&this.state==='fixture-sealing'&&this.barrier&&
   m.epoch===this.epoch&&this.pending.size===0&&m.sealedThrough===this.next-1&&
   this.appendedThrough===m.sealedThrough&&m.sealedThrough>this.sealedThrough){
   this.sealedThrough=m.sealedThrough;this.state='open';
   const barrier=this.barrier;this.barrier=null;barrier.resolve(this.snapshot());return;
  }
  if(m?.type==='rotated'&&this.state==='rotating'&&this.barrier&&
   m.epoch===this.epoch&&this.pending.size===0&&m.sealedThrough===this.next-1&&
   this.appendedThrough===m.sealedThrough){
   this.sealedThrough=m.sealedThrough;this.epoch++;this.state='open';
   const barrier=this.barrier;this.barrier=null;barrier.resolve(this.snapshot());return;
  }
  if(m?.type==='finished'&&this.state==='closing'&&!this.finished&&
   this.pending.size===0&&m.sealedThrough===this.next-1&&
   this.appendedThrough===m.sealedThrough){
   this.sealedThrough=m.sealedThrough;this.finished=true;return;
  }
  this.fail('D8_PROTOCOL');
 }
 submit(sequence,bytes){
  need(this.checkDeadline()&&this.state==='open','D8_NOT_OPEN');
  const invalid=!integer(sequence,0,Number.MAX_SAFE_INTEGER)||sequence!==this.next||
   !Buffer.isBuffer(bytes)||bytes.length===0||bytes.length>this.config.maxFrameBytes;
  if(invalid){this.fail('D8_BAD_RECORD');throw Error('D8_BAD_RECORD');}
  if(this.pending.size>=this.config.maxPendingRecords||
     this.pendingBytes+bytes.length>this.config.maxPendingBytes){
   this.fail('D8_QUEUE_OVERFLOW');throw Error('D8_QUEUE_OVERFLOW');
  }
  const copy=Uint8Array.from(bytes), digest=hash(copy);
  need(this.checkDeadline(),'D8_NOT_OPEN');
  const promise=new Promise((resolve,reject)=>{
   this.pending.set(sequence,{resolve,reject,bytes:copy.byteLength,
    sha256:digest,started:performance.now()});
  });
  promise.catch(()=>{});
  this.pendingBytes+=copy.byteLength;this.next++;
  this.highWaterBytes=Math.max(this.highWaterBytes,this.pendingBytes);
  this.highWaterRecords=Math.max(this.highWaterRecords,this.pending.size);
  try{this.worker.postMessage({type:'append',sequence,bytes:copy},[copy.buffer]);}
  catch{this.fail('D8_POST_MESSAGE');}
  return promise;
 }
 sealFixturePrefix(){
  if(!this.config.synthetic||!this.checkDeadline()||this.state!=='open'||
     this.next-1<=this.sealedThrough)return Promise.reject(Error('D32_FIXTURE_SEAL_ONLY'));
  this.state='fixture-sealing';this.closeStarted=performance.now();
  const promise=new Promise((resolve,reject)=>{this.barrier={resolve,reject};});
  promise.catch(()=>{});
  try{this.worker.postMessage({type:'fixture-seal',epoch:this.epoch,through:this.next-1});}
  catch{this.fail('D8_POST_MESSAGE');}
  return promise;
 }
 rotate(summary){
  if(!this.checkDeadline()||this.state!=='open')return Promise.reject(Error('D8_NOT_OPEN'));
  this.state='rotating';this.closeStarted=performance.now();
  const promise=new Promise((resolve,reject)=>{this.barrier={resolve,reject};});
  promise.catch(()=>{});
  try{this.worker.postMessage({type:'rotate',summary});}catch{this.fail('D8_POST_MESSAGE');}
  return promise;
 }
 close(summary){
  if(!this.checkDeadline()||this.state!=='open')return Promise.reject(Error('D8_NOT_OPEN'));
  this.state='closing';this.closeStarted=performance.now();
  try{this.worker.postMessage({type:'finish',summary});}catch{this.fail('D8_POST_MESSAGE');}
  return this.done;
 }
}

function writer(o){
 const root=o.root,chunksDir=path.join(root,'chunks'),manifestPath=path.join(root,'manifest.json');
 let fd=null,chunk=null,seq=0,epoch=0,epochSeq=0,totalBytes=0,totalRaw=0,sealedThrough=-1,failed=false,lastMono=null;
 const manifest={format:'btc_eth_raw_soak_v10',source:'wss://advanced-trade-ws.coinbase.com',
  source_authentication:o.synthetic?'SYNTHETIC_FIXTURE_NO_EXCHANGE_ATTESTATION':
   'PUBLIC_WEBSOCKET_NO_SIGNED_EXCHANGE_ATTESTATION',products:['BTC-USD','ETH-USD'],
  subscribed_channels:['level2','market_trades','heartbeats'],producer_release:'v20_multiday_bounded',
  synthetic_fixture:o.synthetic,...(o.synthetic?{synthetic_fixture_never_admit:true}:{}),
  ...(o.supervisedThirty?{p0f4_supervised_duration:1800}:{}),
  ...(o.diagnosticTen?{p0d10_diagnostic_only:true}:{}),
  production_candidate_never_admit:true,ready_for_research:false,orders_enabled:false,
  strategy_execution_enabled:false,executable_alpha_verified:false,point_in_time_historical_availability_verified:false,
  status:'CAPTURE_INCOMPLETE_OR_INVALID',complete_sequence_per_connection:false,
  sequence_scope:'PER_WEBSOCKET_CONNECTION',finished:false,finish_reason:'P0E_QUARANTINE_ONLY',
  sampled_from_utc:o.sampledFromUtc,required_duration_seconds:o.duration,max_capture_bytes:o.rawBudgetBytes,
  controlled_fault_injection:null,rolling_policy:{chunk_target_bytes:o.chunkBytes,raw_budget_bytes:o.rawBudgetBytes,
   archived_jsonl_budget_bytes:o.archiveBytes,single_message_can_exceed_chunk_target:true,
   source_connection_continuous_across_chunk_files:true},adapter_variant:'P0E_QUARANTINE_EPOCH_WRITER',chunks:[],connections:[{id:0,state:'UNVERIFIED',messages:0,last_sequence:null}],
  faults:[],bytes:0,messages:0,resource_telemetry:{archive_budget_bytes:o.archiveBytes,disk_reserve_bytes:o.reserveBytes,
   archived_jsonl_bytes:0,peak_rss_bytes:process.memoryUsage.rss(),disk_checks:0,min_available_disk_bytes:null,
   max_write_latency_ns:0,total_write_latency_ns:0,max_fsync_latency_ns:0}};
 const telemetry=manifest.resource_telemetry;
 function timedFsync(handle){const start=process.hrtime.bigint();fs.fsyncSync(handle);
  telemetry.max_fsync_latency_ns=Math.max(telemetry.max_fsync_latency_ns,Number(process.hrtime.bigint()-start));
 }
 function fault(kind,sequence){return o.fault?.kind===kind&&o.fault.sequence===sequence;}
 function persist(){
  const tmp=manifestPath+'.tmp',handle=fs.openSync(tmp,'wx',0o600);
  try{writeAll(handle,Buffer.from(JSON.stringify(manifest)+'\n'));timedFsync(handle);}
  finally{fs.closeSync(handle);}
  fs.renameSync(tmp,manifestPath);syncDir(root);
 }
 function seal(){
  if(fd===null)return;
  if(fault('fsync',chunk.last))throw Error('D8_INJECTED_FSYNC');
  timedFsync(fd);fs.closeSync(fd);fd=null;
  fs.renameSync(chunk.partial,chunk.final);syncDir(chunksDir);
  if(fault('manifest',chunk.last))throw Error('D8_INJECTED_MANIFEST');
  manifest.chunks.push({file:path.relative(root,chunk.final),connection_id:epoch,first_sequence:chunk.first,
   last_sequence:chunk.last,messages:chunk.count,archived_line_bytes:chunk.size,
   raw_text_bytes:chunk.rawSize,first_received_utc:chunk.firstUtc,last_received_utc:chunk.lastUtc,
   archive_sha256:chunk.digest.digest('hex')});
  manifest.bytes+=chunk.rawSize;manifest.messages+=chunk.count;
  manifest.resource_telemetry.archived_jsonl_bytes+=chunk.size;
  manifest.connections[epoch].messages+=chunk.count;manifest.connections[epoch].last_sequence=chunk.last;
  persist();sealedThrough=chunk.lastOrdinal;chunk=null;
 }
 function open(sequence){
  const final=path.join(chunksDir,'chunk_'+String(manifest.chunks.length).padStart(5,'0')+'_conn_'+String(epoch).padStart(3,'0')+'.jsonl');
  const partial=final+'.partial';fd=fs.openSync(partial,'wx',0o600);
  chunk={final,partial,first:sequence,last:sequence,lastOrdinal:-1,count:0,size:0,rawSize:0,firstUtc:null,lastUtc:null,
   digest:crypto.createHash('sha256')};
 }
 function append(m){
  need(m.sequence===seq&&m.bytes instanceof Uint8Array&&
   integer(m.bytes.byteLength,1,o.maxFrameBytes),'D8_BAD_RECORD');
  const bytes=Buffer.from(m.bytes.buffer,m.bytes.byteOffset,m.bytes.byteLength);
  need(bytes[bytes.length-1]===10&&bytes.indexOf(10)===bytes.length-1,'D8_BAD_ENVELOPE');
  const env=JSON.parse(bytes.toString('utf8'));
  need(typeof env.raw_text==='string','D8_BAD_ENVELOPE');
  const rawBytes=Buffer.from(env.raw_text),wire=JSON.parse(env.raw_text);
  need(Object.keys(env).sort().join(',')==='connection_id,local_monotonic_ns,raw_text,received_utc,sha256',
   'D8_BAD_ENVELOPE');
  need(env.connection_id===epoch&&wire.sequence_num===epochSeq&&
   typeof env.local_monotonic_ns==='string'&&/^[0-9]{1,20}$/.test(env.local_monotonic_ns)&&
   typeof env.received_utc==='string'&&Number.isFinite(Date.parse(env.received_utc))&&
   typeof env.raw_text==='string'&&rawBytes.length<=9_000_000&&hash(rawBytes)===env.sha256&&
   ['subscriptions','heartbeats','l2_data','market_trades'].includes(wire.channel)&&
   Array.isArray(wire.events)&&typeof wire.timestamp==='string'&&Number.isFinite(Date.parse(wire.timestamp)),
   'D8_BAD_ENVELOPE');
  const mono=BigInt(env.local_monotonic_ns);
  need(lastMono===null||mono>lastMono,'D8_RECEIVER_CLOCK');
  need(totalBytes+bytes.length<=o.archiveBytes,'D8_ARCHIVE_CAP');
  need(totalRaw+rawBytes.length<=o.rawBudgetBytes,'D8_RAW_CAP');
  const stat=fs.statfsSync(root,{bigint:true});
  const available=stat.bavail*stat.bsize;
  telemetry.disk_checks++;
  const measured=Number(available>BigInt(Number.MAX_SAFE_INTEGER)?BigInt(Number.MAX_SAFE_INTEGER):available);
  telemetry.min_available_disk_bytes=telemetry.min_available_disk_bytes===null?measured:
   Math.min(telemetry.min_available_disk_bytes,measured);
  telemetry.peak_rss_bytes=Math.max(telemetry.peak_rss_bytes,process.memoryUsage.rss());
  need(available>=BigInt(o.reserveBytes)+BigInt(bytes.length),'D8_DISK_RESERVE');
  if(fault('stall',seq)){
   parentPort.postMessage({type:'stalled',sequence:seq});
   Atomics.wait(new Int32Array(o.fault.gate),0,0,15000);
  }
  if(fault('exit',seq))process.exit(72);
  if(chunk&&chunk.count&&chunk.size+bytes.length>o.chunkBytes)seal();
  if(fd===null)open(epochSeq);
  if(fault('partial',seq)){
   fs.writeSync(fd,bytes.subarray(0,Math.floor(bytes.length/2)));
   throw Error('D8_PARTIAL_WRITE');
  }
  const writeStart=process.hrtime.bigint();writeAll(fd,bytes);
  const writeNs=Number(process.hrtime.bigint()-writeStart);
  telemetry.max_write_latency_ns=Math.max(telemetry.max_write_latency_ns,writeNs);
  telemetry.total_write_latency_ns+=writeNs;
  chunk.digest.update(bytes);chunk.size+=bytes.length;
  chunk.count++;chunk.last=epochSeq;chunk.lastOrdinal=seq;chunk.rawSize+=rawBytes.length;chunk.firstUtc??=env.received_utc;
  chunk.lastUtc=env.received_utc;lastMono=mono;totalBytes+=bytes.length;totalRaw+=rawBytes.length;
  parentPort.postMessage({type:'appended',sequence:seq,bytes:bytes.length,
   sha256:hash(bytes),sealedThrough,payload:m.bytes},[m.bytes.buffer]);seq++;epochSeq++;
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
    else if(m.type==='fixture-seal'){
     need(o.synthetic&&m.epoch===epoch&&m.through===seq-1&&m.through>sealedThrough,
      'D8_FIXTURE_SEAL_SCOPE');
     seal();
     need(sealedThrough===m.through,'D8_FIXTURE_SEAL_WATERMARK');
     parentPort.postMessage({type:'fixture-sealed',epoch,sealedThrough});
    }
    else if(m.type==='rotate'||m.type==='finish'){
     const rotating=m.type==='rotate',summary=m.summary;
     need(summary&&summary.connection?.id===epoch&&
      summary.connection.last_sequence===(epochSeq===0?null:epochSeq-1)&&
      summary.connection.messages===epochSeq&&Array.isArray(summary.faults)&&
      summary.faults.length<=epoch+1&&summary.faults.length>=manifest.faults.length&&
      manifest.faults.every((f,i)=>JSON.stringify(f)===JSON.stringify(summary.faults[i]))&&
      (!rotating||epoch<3&&summary.connection.integrity_fault===true&&
       summary.faults.length===epoch+1&&summary.faults.at(-1).connection_id===epoch),
      'D8_FINAL_CONTRACT');
     seal();
     need(manifest.connections[epoch].messages===epochSeq,'D8_SEAL_COUNT');
     manifest.connections[epoch]=summary.connection;manifest.faults=summary.faults;
     const ready=summary.ready_start_utc;
     need(ready===null||typeof ready==='string'&&Number.isFinite(Date.parse(ready)),
      'P0E_READY_CLOCK');
     if(manifest.capture_window_start_ready_utc!==undefined)
      need(ready===manifest.capture_window_start_ready_utc,'P0E_READY_CLOCK_CHANGED');
     if(ready!==null){
      manifest.capture_window_start_ready_utc=ready;
      manifest.capture_window_target_seconds=o.duration;
     }
     if(rotating){
      epoch++;epochSeq=0;
      manifest.connections.push({id:epoch,state:'UNVERIFIED',messages:0,last_sequence:null});
      manifest.total_reconnects=epoch;persist();
      parentPort.postMessage({type:'rotated',epoch:epoch-1,sealedThrough});
     }else{
      need(['DURATION_REACHED','SIGTERM_QUARANTINE','SIGINT_QUARANTINE',
       'NONRECOVERABLE_STORAGE_LIMIT','RECONNECT_BUDGET','STARTUP_READY_TIMEOUT_QUARANTINE',
       'NO_WEBSOCKET','DISK_FAILURE'].includes(summary.finish_reason)||
       ((o.synthetic||o.supervisedThirty||o.diagnosticTen)&&summary.finish_reason==='P0F4_FIRST_SOURCE_FAULT')||
       (o.diagnosticTen&&['P0D10_PRECONNECT_ONLY','P0D10_MAX_WALL'].includes(summary.finish_reason)),
       'D8_FINISH_REASON');
      manifest.finish_reason=summary.finish_reason;manifest.finished_at_utc=new Date().toISOString();
      manifest.total_reconnects=epoch;manifest.finished=true;
      manifest.complete_sequence_per_connection=manifest.connections.every(x=>x.integrity_fault===false);
      manifest.all_connections_have_snapshots=manifest.connections.every(x=>manifest.products.every(p=>x.snapshots?.[p]===true));
      telemetry.peak_rss_bytes=Math.max(telemetry.peak_rss_bytes,process.memoryUsage.rss());
      persist();
      parentPort.postMessage({type:'finished',sealedThrough});parentPort.close();
     }
    }else throw Error('D8_PROTOCOL');
   }catch(e){fail(e);}
  });
 }catch(e){fail(e);}
}
if(!isMainThread)writer(options(workerData));
