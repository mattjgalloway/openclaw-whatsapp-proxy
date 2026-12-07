// Trusted transform: persist references before returning null (HTTP 204, no turn).
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const worker = fileURLToPath(new URL('./receiver.py', import.meta.url));
export default function transform({ payload }) {
  execFileSync('/usr/bin/python3', [worker, 'ingest'], {
    input: JSON.stringify(payload), timeout: 20000, maxBuffer: 4096,
    stdio: ['pipe', 'pipe', 'pipe'],
  });
  return null;
}
