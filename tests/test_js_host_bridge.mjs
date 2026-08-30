import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const temp = mkdtempSync(path.join(tmpdir(), 'borion-js-host-'));
const db = path.join(temp, 'borion.sqlite');
const manual = path.join(temp, 'manual');
const deleted = path.join(temp, 'deleted');
const py = process.env.PYTHON || 'python3';

try {
  const fixture = spawnSync(py, [path.join(here, 'create_host_fixture.py'), db], { cwd: root, encoding: 'utf8' });
  if (fixture.status !== 0) throw new Error(`fixture failed: ${fixture.stdout}\n${fixture.stderr}`);

  const host = spawn(py, [
    path.join(root, 'native-host', 'borion_host.py'),
    '--db', db,
    '--profile-delete-backups', deleted,
    '--manual-backups', manual,
    '--max-request-bytes', '65536',
  ], { cwd: root, stdio: ['pipe', 'pipe', 'pipe'] });

  // Register exit/error listeners immediately after spawn. Registering them
  // only after stdin.end() has a race: a fast host can exit before the
  // listener exists, leaving the test waiting forever.
  const hostExit = new Promise((resolve, reject) => {
    host.once('exit', code => resolve(code));
    host.once('error', reject);
  });

  const rl = readline.createInterface({ input: host.stdout });
  const waiting = [];
  let stderr = '';
  host.stderr.on('data', chunk => { stderr += chunk.toString(); });
  rl.on('line', line => {
    const next = waiting.shift();
    if (!next) throw new Error(`unexpected host response: ${line}`);
    try { next.resolve(JSON.parse(line)); } catch (err) { next.reject(err); }
  });

  let seq = 0;
  function request(command, payload = {}, timeoutMs = 10000) {
    seq += 1;
    return new Promise((resolve, reject) => {
      const entry = {
        resolve: value => { clearTimeout(entry.timer); resolve(value); },
        reject: error => { clearTimeout(entry.timer); reject(error); },
        timer: null,
      };
      entry.timer = setTimeout(() => {
        const idx = waiting.indexOf(entry);
        if (idx >= 0) waiting.splice(idx, 1);
        reject(new Error(`host request timed out: ${command}`));
      }, timeoutMs);
      waiting.push(entry);
      host.stdin.write(JSON.stringify({ id: seq, command, payload }) + '\n', err => {
        if (err) entry.reject(err);
      });
    });
  }

  const boot = await request('desktop_load_account');
  if (!boot.ok) throw new Error(JSON.stringify(boot));
  const ids = boot.result.profiles.map(x => x.id).join(',');
  if (ids !== 'p1,p2') throw new Error(`unexpected profiles: ${ids}`);
  const revision = boot.result.__desktopMeta.profileRevisions.p1;

  const created = await request('desktop_transaction_create', {
    profileId: 'p1',
    item: { id: 'js-host-tx', tipo: 'variavel', nome: 'JS Host', data: '2026-08-28', valor: 42.42 },
    expectedRevision: revision,
  });
  if (!created.ok || created.result.revision !== revision + 1) throw new Error(`create failed: ${JSON.stringify(created)}`);

  const stale = await request('desktop_transaction_delete', {
    profileId: 'p1', entityId: 'js-host-tx', expectedRevision: revision,
  });
  if (stale.ok || stale.error?.type !== 'ConflictError') throw new Error(`stale CAS not typed: ${JSON.stringify(stale)}`);

  const backup = await request('desktop_create_backup', {
    reason: 'js-bridge', path: path.join(temp, 'webview-selected-evil.borion'),
  });
  if (!backup.ok) throw new Error(`backup failed: ${JSON.stringify(backup)}`);
  const actualDir = path.dirname(path.resolve(backup.result.path));
  if (actualDir !== path.resolve(manual)) throw new Error(`WebView controlled backup path: ${backup.result.path}`);

  const health = await request('desktop_health_check');
  if (!health.ok || health.result.ok !== true) throw new Error(`health failed: ${JSON.stringify(health)}`);

  host.stdin.end();
  let exitTimer;
  const exitTimeout = new Promise((_, reject) => {
    exitTimer = setTimeout(() => reject(new Error('host exit timed out')), 10000);
  });
  let exitCode;
  try {
    exitCode = await Promise.race([hostExit, exitTimeout]);
  } finally {
    clearTimeout(exitTimer);
  }
  if (exitCode !== 0) throw new Error(`host exit ${exitCode}: ${stderr}`);
  if (waiting.length) throw new Error(`unresolved host responses: ${waiting.length}`);

  console.log('OK — JavaScript → isolated host → SQLite bridge: load, mutation, typed stale CAS, host-owned backup path and health roundtrip.');
} finally {
  rmSync(temp, { recursive: true, force: true });
}
