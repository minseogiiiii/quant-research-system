/* P0-E separately gated quarantine port of D10; no admission.
   v20 durable multi-day candidate, public read-only; original v14 unchanged.
   A receiver with any reconnect/fault/partial crash is never admitted as a continuous source.
   The collector is UNVERIFIED until real 24h+ evidence passes both parsers. */
/* Isolated public-only BTC/ETH WebSocket chunk audit probe, zero orders. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import net from 'node:net';
import {CollectorArchiveWriter} from './p0e_quarantine_archive_writer.mjs';
import {preserveRejectedRaw} from './p0e_rejected_raw.mjs';
import {requireReceiverScope} from './p0f4_receiver_scope.mjs';
const products=['BTC-USD','ETH-USD'], channels=['level2','market_trades','heartbeats'];
const endpoint='wss://advanced-trade-ws.coinbase.com';
const seconds=Number(process.env.SOAK_DURATION_SECONDS||'150');
function nonnegativeSafeInteger(name, defaultValue, maximum) {
 const value=process.env[name]===undefined?defaultValue:Number(process.env[name]);
 if(!Number.isSafeInteger(value)||value<0||value>maximum)throw Error('Invalid '+name);
 return value;
}
const diskReserveBytes=nonnegativeSafeInteger('SOAK_DISK_RESERVE_BYTES',4*1024**3,10**12);
const archiveBudgetBytes=nonnegativeSafeInteger('SOAK_ARCHIVE_BUDGET_BYTES',20*10**9,80*10**9);
const rawBudgetBytes=nonnegativeSafeInteger('SOAK_RAW_BUDGET_BYTES',15*10**9,60*10**9);
const chunkTargetBytes=nonnegativeSafeInteger('SOAK_CHUNK_LIMIT_BYTES',8_000_000,8_000_000);
// Opt-in fault injection, never enabled for research or live recording.
const faultAfterMessages=nonnegativeSafeInteger('SOAK_TEST_DISCONNECT_AFTER_MESSAGES',0,1_000_000);
const syntheticFixture=process.env.SOAK_TEST_FIXTURE==='1';
const f4Qualification=process.env.P0F4_QUALIFICATION_MODE;
const f4Fixture=f4Qualification==='fixture-v1';
const f4Public=f4Qualification==='supervised-1800-v1';
const diagnostic=process.env.P0D10_DIAGNOSTIC;
const d10Public=diagnostic==='public-v1',d10Fixture=diagnostic==='fixture-v1';
const f4Strict=f4Fixture||f4Public||d10Public||d10Fixture;
const d10ByteLimit=120_000_000;
const d10Dry=process.env.P0D10_DRY_RUN==='1';
if(process.env.P0D10_DRY_RUN!==undefined&&(!d10Dry||!d10Public))
 throw Error('P0D10_DRY_SCOPE');
let f4Scope=null;
const liveTapPath=process.env.V36_LIVE_TAP_SOCKET;
const f4FrameBytes=9_000_000,f4Messages=200_000,f4StreamBytes=500_000_000;
// Test the stricter producer behavior without opening any new public entry.
if(f4Qualification!==undefined&&!f4Public&&(!f4Fixture||!syntheticFixture||
    ![15,35].includes(seconds)||rawBudgetBytes>f4StreamBytes||archiveBudgetBytes>f4StreamBytes))
 throw Error('P0F4_QUALIFICATION_FIXTURE_ONLY');
const frameBytes=f4Strict?f4FrameBytes:18_000_000;
// This port is a separately selected quarantine candidate, NOT the H13 default.
if(process.env.P0E_QUARANTINE_CANDIDATE!=='1'||
   !['0','1'].includes(process.env.SOAK_TEST_FIXTURE??'')||faultAfterMessages!==0)
 throw Error('P0E_EXPLICIT_QUARANTINE_MODE_REQUIRED');
if(diagnostic!==undefined){
 if(f4Qualification!==undefined||liveTapPath!==undefined||
    process.env.P0E_REAL_PREFLIGHT!==undefined||
    (!d10Public&&!d10Fixture)||
    rawBudgetBytes!==d10ByteLimit||archiveBudgetBytes!==d10ByteLimit||
    diskReserveBytes!==4*1024**3||
    (d10Public&&(seconds!==560||syntheticFixture||process.execArgv.length!==0||
      process.env.NODE_OPTIONS||globalThis.WebSocket?.name!=='WebSocket'||
      process.env.GITHUB_ACTIONS!=='true'||process.env.V36_TAP_FIXTURE_MODE||
      process.env.Q292_SYNTHETIC_FAULT))||
    (d10Fixture&&(seconds!==15||!syntheticFixture||
      process.env.V36_TAP_FIXTURE_MODE!=='1'||globalThis.WebSocket?.name!=='Fixture')))
  throw Error('P0D10_DIAGNOSTIC_SCOPE');
}else if(f4Public){
 const fd=process.env.P0F4_SCOPE_PIPE_FD;
 if(syntheticFixture||process.env.P0E_REAL_PREFLIGHT!==undefined||
    process.execArgv.length!==0||process.env.NODE_OPTIONS||
    globalThis.WebSocket?.name!=='WebSocket'||process.env.V36_TAP_FIXTURE_MODE||
    process.env.Q292_SYNTHETIC_FAULT||typeof fd!=='string'||!/^([3-9]|[1-9][0-9]{1,5})$/.test(fd))
  throw Error('P0F4_PUBLIC_SUPERVISOR_REQUIRED');
 f4Scope=requireReceiverScope(Number(fd));
 if(seconds!==f4Scope.duration_s||archiveBudgetBytes!==f4Scope.byte_limit||
    rawBudgetBytes!==f4Scope.byte_limit||diskReserveBytes!==4*1024**3||
    chunkTargetBytes!==8_000_000||typeof liveTapPath!=='string'||
    !path.isAbsolute(liveTapPath)||Buffer.byteLength(liveTapPath)>100||
    path.dirname(liveTapPath)!==process.cwd()||path.basename(liveTapPath)!=='tap.sock')
  throw Error('P0F4_PUBLIC_FIXED_SCOPE');
 const tapInfo=fs.lstatSync(liveTapPath,{throwIfNoEntry:false});
 if(!tapInfo?.isSocket()||tapInfo.uid!==process.getuid()||(tapInfo.mode&0o777)!==0o600)
  throw Error('P0F4_PUBLIC_TAP_REQUIRED');
}else if(syntheticFixture){
 if(process.env.V36_TAP_FIXTURE_MODE!=='1'||globalThis.WebSocket?.name!=='Fixture')
  throw Error('P0E_SYNTHETIC_FIXTURE_REQUIRED');
}else{
 // Trusted local operator only; prohibit test preloads and native-feed claims
 // from an instrumented process. Not proof of exchange authentication.
 if(process.env.P0E_REAL_PREFLIGHT!=='1'||process.execArgv.length!==0||
    process.env.NODE_OPTIONS||globalThis.WebSocket?.name!=='WebSocket'||
    process.env.V36_TAP_FIXTURE_MODE||process.env.Q292_SYNTHETIC_FAULT||
    !Number.isSafeInteger(seconds)||seconds<15||seconds>180)
  throw Error('P0E_REAL_PREFLIGHT_GATED');
}
// The production mode records its own monotonic anchors; no preloaded hooks.
function supervisorClock(name){
 const file='.p0f4-clock-'+name;
 fs.writeFileSync(file+'.tmp',process.hrtime.bigint().toString(),{flag:'wx',mode:0o600});
 fs.renameSync(file+'.tmp',file);
}
if(f4Public){
 supervisorClock('start');
 process.once('exit',()=>supervisorClock('exit'));
}
// Optional out-of-band observation TAP. Existing v20 archival writes and v29
// capture certification remain unchanged. A full/broken tap is permanently
// dropped; never delay or compromise raw disk persistence for the terminal.
// First authentic Coinbase BTC L2 snapshot can exceed 4 MiB. Node's default
// highWaterMark is far too small, and write(false) is NOT a rejected write.
// Bound pending observation bytes without blocking archival writes.
const MAX_TAP_PENDING_BYTES=16*1024*1024;
let liveTap=null, tapUsable=false, resolveTap, tapTimer;
const tapOpened=f4Public?new Promise(resolve=>{
 resolveTap=resolve;
 tapTimer=setTimeout(()=>resolve(false),3000);
}):null;
function tapLost(){
 const hadTap=tapUsable;
 tapUsable=false;
 if(f4Public){resolveTap(false);if(hadTap)void fail('P0F4_TAP_TRANSPORT_LOST');}
}

if(liveTapPath!==undefined){
 if(!path.isAbsolute(liveTapPath)||Buffer.byteLength(liveTapPath)>100||
    (syntheticFixture&&process.env.V36_TAP_FIXTURE_MODE!=='1'))
  throw Error('V36_LIVE_TAP_SOCKET_REQUIRES_ABSOLUTE_PATH_AND_REAL_SOURCE');
 liveTap=new net.Socket({writableHighWaterMark:MAX_TAP_PENDING_BYTES});
 liveTap.connect(liveTapPath);
 liveTap.on('connect',()=>{tapUsable=true;resolveTap?.(true);});
 liveTap.on('error',()=>{tapLost();liveTap?.destroy();});
 liveTap.on('close',tapLost);
}
function observeCommittedEnvelope(bytes){
 if(!tapUsable)return;
 // Bounded by one archive record. No unbounded Socket writable queue.
 if(bytes.length>9_000_000 ||
    liveTap.writableLength+bytes.length>=MAX_TAP_PENDING_BYTES){
  // A tap loss invalidates observer continuity, never the raw archive.
  tapLost();liveTap.destroy();return;
 }
 // Node write(false) means the entire record WAS accepted into the socket
 // buffer. Never discard it merely due to its size. The preflight bound
 // above ensures only a finite amount of pending observation data exists.
 liveTap.write(bytes);
}

// This is a local PID-bound, invalidation-only control message.
// It is not an exchange event and never enters the immutable JSONL archive.
function notifyObserverTransportGap(){
 if(!tapUsable)return;
 const frame=Buffer.from('V36_TAP_CONTROL '+JSON.stringify({
   schema:'v36_tap_transport_control_v1',status:'SOURCE_GAP',
   connection_id:c?.id??null})+'\n');
 if(liveTap.writableLength+frame.length>=MAX_TAP_PENDING_BYTES){
   tapUsable=false;liveTap.destroy();return;
 }
 liveTap.write(frame);
}

if(process.env.SOAK_TEST_FIXTURE!==undefined && !['0','1'].includes(process.env.SOAK_TEST_FIXTURE))throw Error('Bad synthetic fixture flag');
if(rawBudgetBytes<1024||chunkTargetBytes<1024||archiveBudgetBytes<rawBudgetBytes)
 throw Error('D8_BAD_BUDGET');
if(!Number.isSafeInteger(seconds)||seconds<15||seconds>259200)throw Error('D8_BAD_DURATION');
fs.mkdirSync('soak_evidence',{recursive:true});
const root=path.resolve('soak_evidence','coinbase_btc_eth_soak_'+crypto.randomUUID());
const hash=x=>crypto.createHash('sha256').update(x).digest('hex'),utc=()=>new Date().toISOString();
let c=null,committed=null,ws=null,stopped=false,fenced=false,timer=null,readyDeadline=null;
let lastEventMono=process.hrtime.bigint(),acceptedBytes=0,acceptedRaw=0,writer;
let openedMono=null,lastHeartbeatMono=null,lastHeartbeatCounter=null;
let readyStartUtc=null,readyStartMono=null,rejectedBytes=0;
const NS_MS=1_000_000n;
let epoch=0,ordinal=0,rotating=false,backoff=null,finishRequested=null;
const diagnosticDeadline=d10Public?process.hrtime.bigint()+570n*1_000_000_000n:null;
const setupDeadline=process.hrtime.bigint()+45n*1_000_000_000n;
const states=new Map(),faults=[];
const sampledFromUtc=utc();
function fence(){
 if(fenced)return;
 fenced=true;notifyObserverTransportGap();
}
function endTap(){
 tapUsable=false;
 try{if(liveTap&&!liveTap.destroyed){liveTap.setTimeout(3000,()=>liveTap.destroy());liveTap.end();}}catch{}
}
function terminalStorage(reason){
 fence();stopped=true;clearInterval(timer);clearTimeout(backoff);
 try{ws?.close();}catch{}
 endTap();process.exitCode=3;
 console.error('D8_STORAGE_TERMINAL',reason);
}
function append(raw,seq,received,monotonic,state){
 const rawBytes=Buffer.from(raw),bytes=Buffer.from(JSON.stringify({connection_id:c.id,
 received_utc:received,local_monotonic_ns:monotonic,raw_text:raw,sha256:hash(rawBytes)})+'\n');
 if(rawBytes.length>9_000_000||bytes.length>frameBytes||
    (f4Strict&&ordinal>=f4Messages)||
    acceptedRaw+rawBytes.length>rawBudgetBytes||acceptedBytes+bytes.length>archiveBudgetBytes)
  throw Error('SIZE_CAP');
 const index=ordinal;
 states.set(index,state);
 try{writer.submit(index,bytes).catch(()=>{});}
 catch(e){states.delete(index);throw e;}
 ordinal++;acceptedRaw+=rawBytes.length;acceptedBytes+=bytes.length;
}
writer=new CollectorArchiveWriter({root,synthetic:syntheticFixture,quarantine:true,chunkBytes:chunkTargetBytes,
 maxFrameBytes:frameBytes,rawBudgetBytes,archiveBytes:archiveBudgetBytes,reserveBytes:diskReserveBytes,
 duration:seconds,sampledFromUtc,supervisedThirty:f4Public,diagnosticTen:d10Public},
 {onAppend:(bytes,ack)=>{
  const state=states.get(ack.sequence);
  if(!state||state.id!==epoch||state.last_sequence!==(committed?.last_sequence??-1)+1)throw Error('D8_ACK_STATE');
  states.delete(ack.sequence);committed=state;
  if(!fenced)observeCommittedEnvelope(bytes);
  if(readyDeadline===null&&products.every(p=>committed.snapshots[p])){
   readyStartUtc=committed.first_ready_utc;
   readyStartMono=process.hrtime.bigint();
   readyDeadline=readyStartMono+BigInt(seconds+5)*1_000_000_000n;
  }
 },onFailure:reason=>{states.clear();terminalStorage(reason);}});
async function finish(reason){
 if(stopped)return;
 if(rotating){finishRequested??=reason;return;}
 stopped=true;clearInterval(timer);clearTimeout(backoff);
 try{ws?.close();}catch{}
 try{
  const connection=c?{...c,state:fenced?'QUARANTINED':'DISCONNECTED',ended_utc:utc()}:
   {id:epoch,messages:0,last_sequence:null,state:'DISCONNECTED',integrity_fault:true,
    started_utc:utc(),ended_utc:utc(),snapshots:{'BTC-USD':false,'ETH-USD':false},
    updates:{'BTC-USD':0,'ETH-USD':0},became_ready:false,heartbeat_count:0};
  const result=await writer.close({finish_reason:reason,connection,faults,
   ready_start_utc:readyStartUtc,finished_at_utc:utc()});
  if(states.size!==0||result.appendedThrough!==ordinal-1||
     result.sealedThrough!==result.appendedThrough)throw Error('D8_FINAL_WATERMARK');
  if(f4Strict&&liveTapPath!==undefined&&reason==='DURATION_REACHED'&&!fenced){
   const seal={ready_ns:readyStartMono?.toString(),sealed_ns:process.hrtime.bigint().toString(),
    duration:seconds,messages:ordinal,line_bytes:acceptedBytes};
   fs.writeFileSync('.p0f4-producer-seal.tmp',JSON.stringify(seal),{flag:'wx',mode:0o600});
   fs.renameSync('.p0f4-producer-seal.tmp','.p0f4-producer-seal');
  }
  console.log(JSON.stringify({directory:root,status:'CAPTURE_INCOMPLETE_OR_INVALID',
   messages:connection.messages,synthetic_fixture:syntheticFixture,production_admission:false,writer:result}));
  process.exitCode=2;
 }catch(e){terminalStorage('D8_FINALIZE');await writer.abort();}
 finally{endTap();}
}
async function fail(reason,raw){
 if(stopped||rotating||fenced)return;
 fence();
 // Fence before any fault-path disk IO; never publish a rejected frame.
 if(c&&typeof raw==='string'){
  try{
   const receipt=preserveRejectedRaw(root,c.id,raw,{
    reserveBytes:diskReserveBytes,remainingBytes:36_000_000-rejectedBytes});
   c.rejected_raw_receipt=receipt;
   rejectedBytes+=receipt.retained_bytes;
   if(receipt.status!=='RETAINED')reason='P0E_FORENSIC_LIMIT:'+reason;
  }catch{
   c.rejected_raw_receipt={schema:'p0e_rejected_raw_v1',status:'STORAGE_FAILED',
    connection_id:c.id,raw_sha256:hash(raw),raw_bytes:Buffer.byteLength(raw),
    retained_bytes:0};
   reason='P0E_FORENSIC_STORAGE:'+reason;
  }
 }
 faults.push({connection_id:c?.id??epoch,at_utc:utc(),reason:String(reason).slice(0,280)});
 if(c){c.integrity_fault=true;c.state='QUARANTINED';}
 const old=ws;ws=null;try{old?.close();}catch{}
 if(/SIZE_CAP|D8_|P0E_FORENSIC_/.test(String(reason)))return finish('NONRECOVERABLE_STORAGE_LIMIT');
 if(f4Strict)return finish('P0F4_FIRST_SOURCE_FAULT');
 if(epoch>=3)return finish('RECONNECT_BUDGET');
 rotating=true;
 try{
  const connection={...c,state:'QUARANTINED',ended_utc:utc()};
  const result=await writer.rotate({connection,faults,ready_start_utc:readyStartUtc});
  if(states.size!==0||result.appendedThrough!==ordinal-1||result.sealedThrough!==ordinal-1||
     (committed?.last_sequence??null)!==connection.last_sequence)throw Error('D8_EPOCH_BARRIER');
  epoch++;committed=null;c=null;rotating=false;
  if(finishRequested)return finish(finishRequested);
  backoff=setTimeout(connect,500*epoch);
 }catch(e){rotating=false;terminalStorage('D8_ROTATION');await writer.abort();}
}
function connect(){if(stopped||rotating)return;fenced=false;openedMono=null;lastHeartbeatMono=null;lastHeartbeatCounter=null;c={id:epoch,state:'CONNECTING',started_utc:utc(),messages:0,
 last_sequence:null,snapshots:{'BTC-USD':false,'ETH-USD':false},updates:{'BTC-USD':0,'ETH-USD':0},
 heartbeat_count:0,became_ready:false,integrity_fault:false};
 let client;try{client=new WebSocket(endpoint);ws=client;}catch(e){fail('CONNECT:'+e);return;}
 client.addEventListener('open',()=>{if(stopped||ws!==client)return;
 if(diagnostic!==undefined)c.diagnostic_open_callbacks=(c.diagnostic_open_callbacks??0)+1;
 if(f4Strict&&c.state!=='CONNECTING'){
  void fail(diagnostic===undefined?'P0F4_OPEN_CALLBACK_REPEAT':'P0D10_OPEN_CALLBACK_REPEAT');return;
 }
 c.state='CONNECTED';c.connected_utc=utc();openedMono=process.hrtime.bigint();lastEventMono=openedMono;
 if(diagnostic!==undefined){c.diagnostic_subscribe_sends=0;c.diagnostic_subscribe_acks=0;}
 for(const channel of channels){
  try{client.send(JSON.stringify({type:'subscribe',channel,product_ids:products}));}
  catch(err){
   if(!f4Strict)throw err;
   void fail('P0F4_SUBSCRIBE_SEND_FAILED');return;
  }
  // A synchronous transport callback can fence or replace this socket during send.
  if(f4Strict&&(stopped||fenced||ws!==client||c.state!=='CONNECTED'))return;
  if(diagnostic!==undefined)c.diagnostic_subscribe_sends++;
 }});
 client.addEventListener('message',ev=>{if(stopped||ws!==client||c.state!=='CONNECTED')return;
 const received=utc(),mono=process.hrtime.bigint().toString();let raw;
 if(diagnosticDeadline!==null&&BigInt(mono)>=diagnosticDeadline){
  void finish('P0D10_MAX_WALL');return;
 }
 try{if(typeof ev.data!=='string')throw Error('NON_TEXT');raw=ev.data;
 const m=JSON.parse(raw),seq=m.sequence_num;
 if(!Number.isSafeInteger(seq)||seq<0||(c.last_sequence===null?seq!==0:seq!==c.last_sequence+1))throw Error('SEQUENCE_GAP');
 if(!['subscriptions','heartbeats','l2_data','market_trades'].includes(m.channel)||!Array.isArray(m.events))throw Error('CHANNEL');
 const pendingSnapshots={...c.snapshots};const pendingUpdates={...c.updates};
 if(m.channel==='l2_data')for(const e of m.events){if(!products.includes(e.product_id)||!Array.isArray(e.updates)||!['snapshot','update'].includes(e.type))throw Error('BAD_BOOK_EVENT');
 if(e.type==='snapshot'){if(pendingSnapshots[e.product_id]){c.duplicate_snapshot_receipt={schema:'q294_dup_snapshot_v1',connection_id:c.id,sequence:seq,previous_committed_sequence:c.last_sequence,product:e.product_id,event_index:m.events.indexOf(e),event_count:m.events.length,level_count:e.updates.length,already_committed_snapshot:c.snapshots[e.product_id],prior_updates:c.updates[e.product_id],raw_sha256:hash(raw),same_socket:true,root_cause_proven:false};throw Error('DUP_SNAPSHOT');}pendingSnapshots[e.product_id]=true;}
 else {if(!pendingSnapshots[e.product_id])throw Error('UPDATE_BEFORE_SNAPSHOT');pendingUpdates[e.product_id]++;}}
 let nextCounter=lastHeartbeatCounter;
 if(m.channel==='heartbeats'){
  const value=m.events[0]?.heartbeat_counter;
  if(m.events.length!==1||!(Number.isSafeInteger(value)||
     typeof value==='string'&&/^[0-9]{1,16}$/.test(value)))throw Error('HEARTBEAT_SCHEMA');
  nextCounter=Number(value);
  if(!Number.isSafeInteger(nextCounter)||nextCounter<0||
     lastHeartbeatCounter!==null&&nextCounter!==lastHeartbeatCounter+1)
   throw Error('HEARTBEAT_COUNTER_GAP');
 }
 const nextHeartbeatCount=c.heartbeat_count+(m.channel==='heartbeats'?1:0);
 const next={...c,snapshots:pendingSnapshots,updates:pendingUpdates,heartbeat_count:nextHeartbeatCount,
  last_sequence:seq,last_received_utc:received,messages:c.messages+1};
 if(diagnostic!==undefined&&m.channel==='subscriptions')next.diagnostic_subscribe_acks++;
 if(diagnostic!==undefined&&m.channel==='l2_data'&&
    m.events.some(e=>e.type==='snapshot'))next.diagnostic_snapshot_envelopes=(c.diagnostic_snapshot_envelopes??0)+1;
 if(!next.became_ready&&products.every(p=>next.snapshots[p])){
  next.became_ready=true;next.first_ready_utc=received;
 }
 append(raw,seq,received,mono,next);c=next;lastEventMono=BigInt(mono);
 if(m.channel==='heartbeats'){lastHeartbeatCounter=nextCounter;lastHeartbeatMono=BigInt(mono);}
 }catch(e){fail('SOURCE:'+String(e),raw);}});
 client.addEventListener('error',e=>{if(!stopped&&ws===client&&c.state!=='QUARANTINED')fail('ERROR:'+String(e.message||e));});
 client.addEventListener('close',e=>{if(!stopped&&ws===client&&c.state!=='QUARANTINED')fail('CLOSE:'+e.code);});}
await writer.ready;
if(d10Dry)await finish('P0D10_PRECONNECT_ONLY');
process.once('SIGTERM',()=>finish('SIGTERM_QUARANTINE'));
process.once('SIGINT',()=>finish('SIGINT_QUARANTINE'));
let startupTap=true;
if(tapOpened!==null){
 startupTap=await tapOpened;
 clearTimeout(tapTimer);
 if(!startupTap||!tapUsable||process.ppid!==f4Scope.parent_pid||
    Math.floor(Date.now()/1000)>=f4Scope.expires_s){
  liveTap.destroy();await finish('P0F4_FIRST_SOURCE_FAULT');
 }
}
if(!stopped&&typeof WebSocket!=='function')finish('NO_WEBSOCKET');else if(!stopped){connect();
 timer=setInterval(()=>{if(stopped||rotating||fenced)return;
 const now=process.hrtime.bigint();
 if(diagnostic!==undefined&&process.memoryUsage.rss()>536_870_912)fail('P0D10_RSS_BOUND');
 else if(diagnosticDeadline!==null&&now>=diagnosticDeadline)finish('P0D10_MAX_WALL');
 else if(readyDeadline!==null&&now>=readyDeadline)finish('DURATION_REACHED');
 else if(readyDeadline===null&&now>=setupDeadline)finish('STARTUP_READY_TIMEOUT_QUARANTINE');
 else if(c?.state==='CONNECTED'&&now-lastEventMono>12000n*NS_MS)fail('STALE_FEED');
 else if(c?.state==='CONNECTED'&&openedMono!==null&&
  (lastHeartbeatMono===null?now-openedMono>9000n*NS_MS:now-lastHeartbeatMono>4500n*NS_MS))
  fail(lastHeartbeatMono===null?'FIRST_HEARTBEAT_TIMEOUT':'HEARTBEAT_STALE_FORCE_CLOSE');
 },100);}
