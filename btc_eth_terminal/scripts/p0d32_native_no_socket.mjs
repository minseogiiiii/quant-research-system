/* D32 dry adapter only. This module has no source, receiver, or socket API. */
import fs from 'node:fs';
import path from 'node:path';
import {CollectorArchiveWriter} from './p0e_quarantine_archive_writer.mjs';

const [mode,work,...extra]=process.argv.slice(2);
if(mode!=='--preconnect-only'||!work||extra.length||process.execArgv.length||
 process.env.P0D32_NO_SOCKET!=='1'||process.env.NODE_OPTIONS||
 Object.keys(process.env).some(k=>!['P0D32_NO_SOCKET','PATH'].includes(k))||
 !path.isAbsolute(work)||fs.realpathSync(work)!==work)
 throw Error('D32_PRECONNECT_ONLY');
const stat=fs.statSync(work);
if(!stat.isDirectory()||stat.uid!==process.getuid()||(stat.mode&0o077)!==0||
 fs.readdirSync(work).length)throw Error('D32_PRIVATE_EMPTY_WORKSPACE');
const {bavail,bsize}=fs.statfsSync(work,{bigint:true});
if(bavail*bsize<6_988_709_120n)throw Error('D32_PREFLIGHT_DISK');

const utc=new Date().toISOString();
const writer=new CollectorArchiveWriter({root:path.join(work,'archive'),
 synthetic:false,quarantine:true,supervisedThirty:true,duration:1800,
 chunkBytes:8_000_000,maxFrameBytes:9_000_000,reserveBytes:4*1024**3,
 archiveBytes:500_000_000,rawBudgetBytes:500_000_000,sampledFromUtc:utc});
try{
 await writer.ready;
 const finished=await writer.close({finish_reason:'SIGTERM_QUARANTINE',
  ready_start_utc:null,finished_at_utc:utc,
  connection:{id:0,state:'DISCONNECTED',messages:0,last_sequence:null,
   integrity_fault:false,ended_utc:utc},faults:[]});
 if(finished.state!=='closed'||finished.pendingRecords!==0||
    finished.sealedThrough!==-1||finished.acceptedThrough!==-1)
  throw Error('D32_EMPTY_SEAL_REQUIRED');
}catch(err){await writer.abort();throw err;}
