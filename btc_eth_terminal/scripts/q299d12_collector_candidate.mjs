/* v20 durable multi-day candidate, public read-only; original v14 unchanged.
   A receiver with any reconnect/fault/partial crash is never admitted as a continuous source.
   The collector is UNVERIFIED until real 24h+ evidence passes both parsers. */
/* Isolated public-only BTC/ETH WebSocket chunk audit probe, zero orders. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import net from 'node:net';
import {CollectorArchiveWriter,encodeOwnedArchive} from './q299d12_v20_archive_writer.mjs';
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
if(!syntheticFixture||process.env.V36_TAP_FIXTURE_MODE!=='1'||
   globalThis.WebSocket?.name!=='Fixture'||faultAfterMessages!==0)
 throw Error('D8_SYNTHETIC_FIXTURE_ONLY');
// Optional out-of-band observation TAP. Existing v20 archival writes and v29
// capture certification remain unchanged. A full/broken tap is permanently
// dropped; never delay or compromise raw disk persistence for the terminal.
const liveTapPath=process.env.V36_LIVE_TAP_SOCKET;
// First authentic Coinbase BTC L2 snapshot can exceed 4 MiB. Node's default
// highWaterMark is far too small, and write(false) is NOT a rejected write.
// Bound pending observation bytes without blocking archival writes.
const MAX_TAP_PENDING_BYTES=16*1024*1024;
let liveTap=null, tapUsable=false;
if(liveTapPath!==undefined){
 if(!path.isAbsolute(liveTapPath)||Buffer.byteLength(liveTapPath)>100||
    (syntheticFixture&&process.env.V36_TAP_FIXTURE_MODE!=='1'))
  throw Error('V36_LIVE_TAP_SOCKET_REQUIRES_ABSOLUTE_PATH_AND_REAL_SOURCE');
 liveTap=new net.Socket({writableHighWaterMark:MAX_TAP_PENDING_BYTES});
 liveTap.connect(liveTapPath);
 liveTap.on('connect',()=>{tapUsable=true;});
 liveTap.on('error',()=>{tapUsable=false;liveTap?.destroy();});
 liveTap.on('close',()=>{tapUsable=false;});
}
function observeCommittedEnvelope(bytes){
 if(!tapUsable)return;
 // Bounded by one archive record. No unbounded Socket writable queue.
 if(bytes.length>9_000_000 ||
    liveTap.writableLength+bytes.length>=MAX_TAP_PENDING_BYTES){
  // A tap loss invalidates observer continuity, never the raw archive.
  tapUsable=false;liveTap.destroy();return;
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
let lastEventMs=Date.now(),acceptedBytes=0,acceptedRaw=0,writer;
let epoch=0,ordinal=0,rotating=false,backoff=null,finishRequested=null;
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
 const rawBytes=Buffer.from(raw),bytes=encodeOwnedArchive(JSON.stringify({connection_id:c.id,
 received_utc:received,local_monotonic_ns:monotonic,raw_text:raw,sha256:hash(rawBytes)})+'\n');
 const lineBytes=bytes.length;
 if(rawBytes.length>9_000_000||lineBytes>18_000_000||
    acceptedRaw+rawBytes.length>rawBudgetBytes||acceptedBytes+lineBytes>archiveBudgetBytes)
  throw Error('SIZE_CAP');
 const index=ordinal;
 states.set(index,state);
 try{writer.submitOwned(index,bytes).catch(()=>{});}
 catch(e){states.delete(index);throw e;}
 ordinal++;acceptedRaw+=rawBytes.length;acceptedBytes+=lineBytes;
}
writer=new CollectorArchiveWriter({root,synthetic:true,chunkBytes:chunkTargetBytes,
 maxFrameBytes:18_000_000,rawBudgetBytes,archiveBytes:archiveBudgetBytes,reserveBytes:diskReserveBytes,
 duration:seconds,sampledFromUtc},
 {onAppend:(bytes,ack)=>{
  const state=states.get(ack.sequence);
  if(!state||state.id!==epoch||state.last_sequence!==(committed?.last_sequence??-1)+1)throw Error('D8_ACK_STATE');
  states.delete(ack.sequence);committed=state;
  if(!fenced)observeCommittedEnvelope(bytes);
  if(readyDeadline===null&&products.every(p=>committed.snapshots[p]))
   readyDeadline=process.hrtime.bigint()+BigInt(seconds+5)*1_000_000_000n;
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
  const result=await writer.close({finish_reason:reason,connection,faults,finished_at_utc:utc()});
  if(states.size!==0||result.appendedThrough!==ordinal-1||
     result.sealedThrough!==result.appendedThrough)throw Error('D8_FINAL_WATERMARK');
  console.log(JSON.stringify({directory:root,status:'CAPTURE_INCOMPLETE_OR_INVALID',
   messages:connection.messages,synthetic_fixture:true,writer:result}));
  process.exitCode=2;
 }catch(e){terminalStorage('D8_FINALIZE');await writer.abort();}
 finally{endTap();}
}
async function fail(reason){
 if(stopped||rotating||fenced)return;
 fence();
 faults.push({connection_id:c?.id??epoch,at_utc:utc(),reason:String(reason).slice(0,280)});
 if(c){c.integrity_fault=true;c.state='QUARANTINED';}
 const old=ws;ws=null;try{old?.close();}catch{}
 if(/SIZE_CAP|D8_/.test(String(reason)))return finish('NONRECOVERABLE_STORAGE_LIMIT');
 if(epoch>=3)return finish('RECONNECT_BUDGET');
 rotating=true;
 try{
  const connection={...c,state:'QUARANTINED',ended_utc:utc()};
  const result=await writer.rotate({connection,faults});
  if(states.size!==0||result.appendedThrough!==ordinal-1||result.sealedThrough!==ordinal-1||
     (committed?.last_sequence??null)!==connection.last_sequence)throw Error('D8_EPOCH_BARRIER');
  epoch++;committed=null;c=null;rotating=false;
  if(finishRequested)return finish(finishRequested);
  backoff=setTimeout(connect,500*epoch);
 }catch(e){rotating=false;terminalStorage('D8_ROTATION');await writer.abort();}
}
function connect(){if(stopped||rotating)return;fenced=false;c={id:epoch,state:'CONNECTING',started_utc:utc(),messages:0,
 last_sequence:null,snapshots:{'BTC-USD':false,'ETH-USD':false},updates:{'BTC-USD':0,'ETH-USD':0},
 heartbeat_count:0,became_ready:false,integrity_fault:false};
 let client;try{client=new WebSocket(endpoint);ws=client;}catch(e){fail('CONNECT:'+e);return;}
 client.addEventListener('open',()=>{if(stopped||ws!==client)return;c.state='CONNECTED';c.connected_utc=utc();lastEventMs=Date.now();
 for(const channel of channels)client.send(JSON.stringify({type:'subscribe',channel,product_ids:products}));});
 client.addEventListener('message',ev=>{if(stopped||ws!==client||c.state!=='CONNECTED')return;
 const received=utc(),mono=process.hrtime.bigint().toString();let raw;
 try{if(typeof ev.data!=='string')throw Error('NON_TEXT');raw=ev.data;
 const m=JSON.parse(raw),seq=m.sequence_num;
 if(!Number.isSafeInteger(seq)||seq<0||(c.last_sequence===null?seq!==0:seq!==c.last_sequence+1))throw Error('SEQUENCE_GAP');
 if(!['subscriptions','heartbeats','l2_data','market_trades'].includes(m.channel)||!Array.isArray(m.events))throw Error('CHANNEL');
 const pendingSnapshots={...c.snapshots};const pendingUpdates={...c.updates};
 if(m.channel==='l2_data')for(const e of m.events){if(!products.includes(e.product_id)||!Array.isArray(e.updates)||!['snapshot','update'].includes(e.type))throw Error('BAD_BOOK_EVENT');
 if(e.type==='snapshot'){if(pendingSnapshots[e.product_id]){c.duplicate_snapshot_receipt={schema:'q294_dup_snapshot_v1',connection_id:c.id,sequence:seq,previous_committed_sequence:c.last_sequence,product:e.product_id,event_index:m.events.indexOf(e),event_count:m.events.length,level_count:e.updates.length,already_committed_snapshot:c.snapshots[e.product_id],prior_updates:c.updates[e.product_id],raw_sha256:hash(raw),same_socket:true,root_cause_proven:false};throw Error('DUP_SNAPSHOT');}pendingSnapshots[e.product_id]=true;}
 else {if(!pendingSnapshots[e.product_id])throw Error('UPDATE_BEFORE_SNAPSHOT');pendingUpdates[e.product_id]++;}}
 const nextHeartbeatCount=c.heartbeat_count+(m.channel==='heartbeats'?1:0);
 const next={...c,snapshots:pendingSnapshots,updates:pendingUpdates,heartbeat_count:nextHeartbeatCount,
  last_sequence:seq,last_received_utc:received,messages:c.messages+1};
 if(!next.became_ready&&products.every(p=>next.snapshots[p])){
  next.became_ready=true;next.first_ready_utc=received;
 }
 append(raw,seq,received,mono,next);c=next;lastEventMs=Date.now();
 }catch(e){fail('SOURCE:'+String(e));}});
 client.addEventListener('error',e=>{if(!stopped&&ws===client&&c.state!=='QUARANTINED')fail('ERROR:'+String(e.message||e));});
 client.addEventListener('close',e=>{if(!stopped&&ws===client&&c.state!=='QUARANTINED')fail('CLOSE:'+e.code);});}
await writer.ready;
process.once('SIGTERM',()=>finish('SIGTERM_QUARANTINE'));
process.once('SIGINT',()=>finish('SIGINT_QUARANTINE'));
if(typeof WebSocket!=='function')finish('NO_WEBSOCKET');else{connect();
 timer=setInterval(()=>{if(stopped||rotating||fenced)return;
 const now=process.hrtime.bigint();
 if(readyDeadline!==null&&now>=readyDeadline)finish('DURATION_REACHED');
 else if(readyDeadline===null&&now>=setupDeadline)finish('STARTUP_READY_TIMEOUT_QUARANTINE');
 else if(c?.state==='CONNECTED'&&Date.now()-lastEventMs>12000)fail('STALE_FEED');},1000);}
