/* Bounded, durable rejected-wire receipt. Not part of the admitted JSONL stream. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

export function preserveRejectedRaw(root,connection,raw,{reserveBytes,remainingBytes}){
 if(!path.isAbsolute(root)||!Number.isSafeInteger(connection)||connection<0||connection>3||
    typeof raw!=='string'||!Number.isSafeInteger(reserveBytes)||reserveBytes<0||
    !Number.isSafeInteger(remainingBytes)||remainingBytes<0||remainingBytes>36_000_000)
  throw Error('P0E_FORENSIC_CONTRACT');
 const raw_bytes=Buffer.byteLength(raw),raw_sha256=crypto.createHash('sha256').update(raw).digest('hex');
 const base={schema:'p0e_rejected_raw_v1',connection_id:connection,raw_bytes,raw_sha256};
 if(raw_bytes===0||raw_bytes>9_000_000||raw_bytes>remainingBytes)
  return {...base,status:'LIMIT',retained_bytes:0};
 const stat=fs.statfsSync(root,{bigint:true});
 if(stat.bavail*stat.bsize<BigInt(reserveBytes)+BigInt(raw_bytes))
  return {...base,status:'DISK_RESERVE',retained_bytes:0};
 const file='rejected_'+connection+'_'+crypto.randomUUID()+'.txt';
 const handle=fs.openSync(path.join(root,file),'wx',0o600);
 try{
  const bytes=Buffer.from(raw);
  if(fs.writeSync(handle,bytes)!==bytes.length)throw Error('P0E_FORENSIC_SHORT_WRITE');
  fs.fsyncSync(handle);
 }finally{fs.closeSync(handle);}
 const dir=fs.openSync(root,fs.constants.O_RDONLY);
 try{fs.fsyncSync(dir);}finally{fs.closeSync(dir);}
 return {...base,status:'RETAINED',retained_bytes:raw_bytes,file};
}
