// Parent/receiver bootstrap contract only. This module never connects or records.
import fs from 'node:fs';

const MAX_BYTES = 512;
const KEYS = [
  'byte_limit', 'duration_s', 'expires_s', 'head_sha', 'line_limit',
  'message_limit', 'orders_enabled', 'parent_pid', 'reconnect_limit',
  'run_id', 'runtime_sha', 'schema',
];

function reject() { throw new Error('P0F4_RECEIVER_SCOPE_REJECTED'); }

export function parseReceiverScope(raw, parentPid, now) {
  if (!Buffer.isBuffer(raw) || raw.length < 1 || raw.length > MAX_BYTES) reject();
  const text = raw.toString('utf8');
  let obj;
  try { obj = JSON.parse(text); } catch { reject(); }
  if (obj === null || typeof obj !== 'object' || Array.isArray(obj)) reject();
  const keys = Object.keys(obj).sort();
  // Strict canonical wire: rejects duplicate keys, extra payloads and trailing data.
  if (keys.join(',') !== KEYS.join(',') ||
      JSON.stringify(Object.fromEntries(keys.map(k => [k, obj[k]]))) + '\n' !== text ||
      obj.schema !== 'p0f4_parent_receiver_scope_v1' ||
      typeof obj.head_sha !== 'string' || !/^[a-f0-9]{40}$/.test(obj.head_sha) ||
      typeof obj.runtime_sha !== 'string' || !/^[a-f0-9]{64}$/.test(obj.runtime_sha) ||
      typeof obj.run_id !== 'string' || !/^[1-9][0-9]{0,18}$/.test(obj.run_id) ||
      BigInt(obj.run_id) > 9223372036854775807n ||
      !Number.isSafeInteger(obj.parent_pid) || obj.parent_pid <= 1 ||
      obj.parent_pid !== parentPid || !Number.isSafeInteger(obj.expires_s) ||
      !Number.isSafeInteger(now) || now >= obj.expires_s || obj.expires_s > now + 30 ||
      obj.duration_s !== 1800 || obj.byte_limit !== 500000000 ||
      obj.line_limit !== 9000000 || obj.message_limit !== 200000 ||
      obj.reconnect_limit !== 0 || obj.orders_enabled !== false) reject();
  return Object.freeze(obj);
}

export function requireReceiverScope(fd) {
  let pollFd;
  try {
    if (!Number.isSafeInteger(fd) || fd < 3) reject();
    const original = fs.fstatSync(fd, {bigint: true});
    if (!original.isFIFO()) reject();
    // Duplicate the inherited FIFO without blocking on a missing/late parent write.
    pollFd = fs.openSync(`/proc/self/fd/${fd}`, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK);
    const probed = fs.fstatSync(pollFd, {bigint: true});
    if (!probed.isFIFO() || original.dev !== probed.dev || original.ino !== probed.ino) reject();
    const raw = Buffer.alloc(MAX_BYTES + 1);
    const count = fs.readSync(pollFd, raw, 0, raw.length, null);
    // A conforming supervisor atomically prefills the pipe and closes its writer.
    // Require actual EOF; EAGAIN indicates that the writer has not closed.
    if (fs.readSync(pollFd, Buffer.alloc(1), 0, 1, null) !== 0) reject();
    return parseReceiverScope(raw.subarray(0, count), process.ppid, Math.floor(Date.now() / 1000));
  } catch {
    reject();
  } finally {
    if (pollFd !== undefined) {
      try { fs.closeSync(pollFd); } catch {}
    }
    if (Number.isSafeInteger(fd) && fd >= 3) {
      try { fs.closeSync(fd); } catch {}
    }
  }
}
