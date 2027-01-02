// Physical end-to-end run of the free rental (Compute and VS Code), on this computer's real GPU.
// Not part of CI: it needs an idle NVIDIA card, Docker, and a disposable PostgreSQL
// and Redis on localhost. The real API (src/server.ts) and the real agent (python -m
// gpubnb_agent) run as processes and talk over HTTPS; two accounts use only the HTTP
// routes of the web pages. The installed GPUbnb Host and the public site are untouched.
//
//   DATABASE_URL=… REDIS_URL=… npx tsx test/physical/free-compute-two-accounts.ts <workdir> [stop] [outage] [expiry] [developer] [serve]
//
// developer also needs DEVELOPER_IMAGE=ghcr.io/khemisset18/gpubnb-developer@sha256:… (pulled)
// and STUDIO_IMAGE=ghcr.io/khemisset18/gpubnb-studio@sha256:… (every other work space; SPACES=ai,video to run only some;
// CUT_STUDY=1 to cut each side's network; UPLOAD_KBIT=4000 to give the agent a home upload link; SITE_MS=600 to make the site as slow to answer as the public one;
// NO_LIVE=1 to refuse the Host's permanent connection, as an older site does),
// and Chrome (CHROME_BIN). An installed Host removes the VS Code containers it does not know:
// the agent of this run therefore names its own differently.
//
// <workdir>/tls must hold key.pem and cert.pem for localhost, and the image must exist
// locally as ghcr.io/khemisset18/compute-batch.
import assert from 'node:assert/strict';
import { execFile, execFileSync, spawn, type ChildProcess } from 'node:child_process';
import { createHash, createHmac, randomBytes } from 'node:crypto';
import { createWriteStream, existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { request as httpRequest } from 'node:http';
import { createServer } from 'node:https';
import { connect } from 'node:net';
import { Transform } from 'node:stream';
import { dirname, join, delimiter } from 'node:path';
import { fileURLToPath } from 'node:url';
import { PrismaClient } from '@prisma/client';
import { Redis } from 'ioredis';
import { createExactGpuListing } from '../../src/rental-listing-service.js';

const [workdir, ...names] = process.argv.slice(2);
if (!workdir) throw new Error('workdir required');
if (new URL(process.env.DATABASE_URL!).hostname !== 'localhost') throw new Error('disposable local database required');
const scenarios = names.length ? names : ['stop', 'outage', 'expiry'];
const apiDir = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const agentDir = join(apiDir, '..', '..', 'agent');
const repository = 'ghcr.io/khemisset18/compute-batch';
const API_PORT = 38_410, TLS_PORT = 38_443;
const base = `https://localhost:${TLS_PORT}`;
process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0'; // This script only; the agent verifies the certificate.
const started = Date.now();
const say = (text: string) => console.log(`[${((Date.now() - started) / 1000).toFixed(1).padStart(6)}s] ${text}`);
const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms));
async function until<T>(label: string, seconds: number, probe: () => Promise<T | null | undefined | false>): Promise<T> {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) { const value = await probe(); if (value) return value; await sleep(1000); }
  throw new Error(`timeout: ${label}`);
}

const developerImage = process.env.DEVELOPER_IMAGE ?? '';
if (scenarios.includes('developer') && !/@sha256:[a-f0-9]{64}$/.test(developerImage)) throw new Error('DEVELOPER_IMAGE required');
const studioImage = process.env.STUDIO_IMAGE ?? '';
const studioSpaces = studioImage && !process.env.GAMING_IMAGE ? ['data', 'ai', 'security-lab'] : [];
const gamingImage = process.env.GAMING_IMAGE ?? '';
// One image for every space with a screen.
const screens = gamingImage ? ['gaming', 'cloud-desktop', 'creator', 'video', 'audio', 'developer', 'data', 'ai', 'security-lab', 'mobile', 'cad'] : [], screenSpaces = gamingImage ? screens : [];
const digest = execFileSync('docker', ['image', 'ls', '--digests', '--no-trunc', '--format', '{{.Digest}}', repository], { encoding: 'utf8' }).trim().split(/\s+/)[0]!;
const [gpuName, gpuDriver, gpuUuid] = execFileSync('nvidia-smi', ['--query-gpu=name,driver_version,uuid', '--format=csv,noheader'], { encoding: 'utf8' }).trim().split(/\s*,\s*/);

// Same registry format and checks as production, for this exact card, driver and image.
const admission = join(workdir, 'admission');
mkdirSync(join(admission, 'evidence'), { recursive: true });
const note = Buffer.from(`local physical run: ${gpuName} ${gpuDriver} ${digest}\n`);
const evidence = { sha256: createHash('sha256').update(note).digest('hex'), uri: 'local:physical-run' };
writeFileSync(join(admission, 'evidence', evidence.sha256), note);
const empty = (commercial: boolean) => ({ commercial, hardware: [], drivers: [], engines: [], images: [] });
writeFileSync(join(admission, 'registry.json'), JSON.stringify({ schema: 1, revocations: [], profiles: {
  OPEN: empty(true), LICENSED: empty(true), EXPERIMENTAL: { commercial: false,
    hardware: [{ id: 'hw', vendor: 'NVIDIA', model: gpuName, minVramMiB: 1024, evidence }],
    drivers: [{ id: 'drv', vendor: 'NVIDIA', version: gpuDriver, hardware: ['hw'], evidence }],
    engines: [...screenSpaces.map(workspace => ({ id: workspace, workspace, version: '1', hardware: ['hw'], drivers: ['drv'], evidence })),
      { id: 'engine', workspace: 'compute', version: '1', hardware: ['hw'], drivers: ['drv'], evidence },
      ...(developerImage && !gamingImage ? [{ id: 'editor', workspace: 'developer', version: '1', hardware: ['hw'], drivers: ['drv'], evidence }] : []),
      ...studioSpaces.map(workspace => ({ id: `studio-${workspace}`, workspace, version: '1', hardware: ['hw'], drivers: ['drv'], evidence }))],
    images: [...screenSpaces.map(workspace => ({ id: `${workspace}-image`, workspace, engine: workspace, digest: gamingImage.split('@')[1], evidence, licences: { policy: 'open', report: evidence, grants: [] } })),
      { id: 'image', workspace: 'compute', engine: 'engine', digest, evidence, licences: { policy: 'open', report: evidence, grants: [] } },
      ...(developerImage && !gamingImage ? [{ id: 'editor-image', workspace: 'developer', engine: 'editor', digest: developerImage.split('@')[1], evidence, licences: { policy: 'open', report: evidence, grants: [] } }] : []),
      ...studioSpaces.map(workspace => ({ id: `studio-image-${workspace}`, workspace, engine: `studio-${workspace}`, digest: studioImage.split('@')[1], evidence, licences: { policy: 'open', report: evidence, grants: [] } }))] },
} }));

const db = new PrismaClient();
const redis = new Redis(process.env.REDIS_URL!);
await redis.flushall();
const secret = randomBytes(32).toString('hex');
const children: ChildProcess[] = [];
let agent: ChildProcess | null = null;
const configDir = join(workdir, 'agent-config');
rmSync(configDir, { recursive: true, force: true });
mkdirSync(configDir, { recursive: true });
const agentEnv = { ...process.env, GPUBNB_CONFIG_DIR: configDir, PYTHONPATH: [agentDir, process.env.DIRECT_LINK_LIB].filter(Boolean).join(delimiter), PYTHONIOENCODING: 'utf-8' };
const agentLog = join(workdir, 'agent.log'), apiLog = join(workdir, 'api.log');
// Asynchronous: the HTTPS proxy the agent talks to lives in this same process.
const python = (args: string[], tolerate = false) => new Promise<void>((resolve, reject) => execFile('python', ['-m', 'gpubnb_agent', ...args],
  { cwd: agentDir, env: agentEnv, encoding: 'utf8' }, (error, stdout) => (error && !tolerate ? reject(new Error(`${args[0]}: ${stdout.slice(-600)} ${error.message}`)) : resolve())));

function startApi(machineId?: string) {
  const child = spawn(process.execPath, ['--import', 'tsx', 'src/server.ts'], { cwd: apiDir, stdio: ['ignore', 'pipe', 'pipe'], env: {
    ...process.env, NODE_ENV: 'development', PORT: String(API_PORT), API_BIND_HOST: '127.0.0.1', SESSION_SECRET: secret,
    INTERNAL_SERVICE_TOKEN: randomBytes(24).toString('hex'), PLATFORM_WALLET: '11111111111111111111111111111111',
    SOLANA_CLUSTER: 'devnet', ALLOW_MAINNET: 'false', ESCROW_PROGRAM_ID: 'NOT_DEPLOYED_YET', BETA_TEST_DEV_BYPASS: 'true',
    ADMISSION_REGISTRY_PATH: join(admission, 'registry.json'), HEARTBEAT_OFFLINE_SECONDS: '300',
    ...(machineId ? { STAGING_COMPUTE_ENABLE_LIFECYCLE: 'true', STAGING_COMPUTE_MACHINE_ID: machineId, STAGING_COMPUTE_IMAGE_DIGEST: digest } : {}),
  } });
  const log = createWriteStream(apiLog, { flags: 'a' });
  child.stdout!.pipe(log); child.stderr!.pipe(log);
  children.push(child);
  return child;
}
const healthy = () => until('API health', 90, async () => (await fetch(`${base}/health`).catch(() => null))?.ok);
const launcher = join(workdir, 'agent-launcher.py');
writeFileSync(launcher, `import runpy, sys
import gpubnb_agent.workspace_gateway as gateway
for name in ("CONTAINER_PREFIX", "PROXY_PREFIX", "VOLUME_PREFIX", "INTERNAL_NETWORK_PREFIX"):
    setattr(gateway, name, "essai-" + getattr(gateway, name))
from gpubnb_agent import gaming_space
for name in ("GUARD_PREFIX", "EGRESS_PREFIX"):
    setattr(gaming_space, name, "essai-" + getattr(gaming_space, name))
sys.argv = ["gpubnb_agent", "_run"]
runpy.run_module("gpubnb_agent", run_name="__main__")
`);
function startAgent() {
  agent = spawn('python', [launcher], { cwd: agentDir, env: agentEnv, stdio: ['ignore', 'pipe', 'pipe'] });
  const log = createWriteStream(agentLog, { flags: 'a' });
  agent.stdout!.pipe(log); agent.stderr!.pipe(log);
}
async function killAgent() {
  const child = agent!;
  agent = null;
  child.kill('SIGKILL');
  await new Promise(resolve => child.once('exit', resolve));
  rmSync(join(configDir, 'agent.pid'), { force: true });
}
const uploadKbit = Number(process.env.UPLOAD_KBIT ?? 0);
const siteMs = Number(process.env.SITE_MS ?? 0);
let linkFreeAt = 0;
// The owner's home upload link: one line shared by everything the agent sends.
let uploaded = 0;
// Everything that leaves the site, as its host counts it.
let served = 0;
const counted = () => new Transform({ transform(chunk: Buffer, _encoding, done) { served += chunk.length; done(null, chunk); } });
// CUT_STUDY=1: a side loses its network without a word, as with a cable pulled out. Its open connections never speak again.
const cut = { renter: false, owner: false }, wires = { renter: new Set<() => void>(), owner: new Set<() => void>() };
const homeUpload = () => new Transform({ highWaterMark: 16_384, transform(chunk: Buffer, _encoding, done) {
  uploaded += chunk.length;
  if (!uploadKbit) { done(null, chunk); return; }
  // A timer that rings late (15 ms on Windows) must not make the line slower than asked.
  linkFreeAt = Math.max(linkFreeAt, Date.now() - 30) + chunk.length * 8 / uploadKbit;
  if (linkFreeAt <= Date.now()) { done(null, chunk); return; }
  setTimeout(() => done(null, chunk), linkFreeAt - Date.now());
} });
const proxy = createServer({ key: readFileSync(join(workdir, 'tls/key.pem')), cert: readFileSync(join(workdir, 'tls/cert.pem')) }, (req, res) => {
  if (cut[req.url!.startsWith('/agent/') ? 'owner' : 'renter']) return; // no answer at all
  const forward = httpRequest({ host: '127.0.0.1', port: API_PORT, method: req.method, path: req.url, headers: req.headers }, answer => {
    const reply = () => { served += answer.rawHeaders.join('').length + 2 * answer.rawHeaders.length + 20; res.writeHead(answer.statusCode!, answer.headers); answer.pipe(counted()).pipe(res); };
    if (siteMs && req.url!.startsWith('/agent/')) setTimeout(reply, siteMs); else reply();
  });
  forward.on('error', () => { res.writeHead(502); res.end(); });
  if (req.url!.startsWith('/agent/')) req.pipe(homeUpload()).pipe(forward); else req.pipe(forward);
});
proxy.on('upgrade', (req, socket, head) => {
  const live = req.url!.startsWith('/agent/');
  const side = live ? 'owner' : 'renter';
  if (cut[side]) return;
  if (live && process.env.NO_LIVE) { socket.end('HTTP/1.1 404 Not Found\r\nConnection: close\r\nContent-Length: 0\r\n\r\n'); return; }
  const upstream = connect(API_PORT, '127.0.0.1', () => {
    const headers = req.rawHeaders.reduce((text, value, index) => text + value + (index % 2 ? '\r\n' : ': '), '');
    upstream.write(`${req.method} ${req.url} HTTP/1.1\r\n${headers}\r\n`);
    upstream.write(head);
    const out = counted(); upstream.pipe(out).pipe(socket);
    if (live) socket.pipe(homeUpload()).pipe(upstream); else socket.pipe(upstream);
    const silence = () => { upstream.unpipe(socket); socket.unpipe(); socket.pause(); upstream.pause(); };
    wires[side].add(silence); socket.on('close', () => wires[side].delete(silence));
  });
  upstream.on('error', () => socket.destroy()); socket.on('error', () => upstream.destroy());
});

async function account(name: string, canHost: boolean) {
  const wallet = `${name}_${randomBytes(5).toString('hex')}`;
  const user = await db.user.create({ data: { wallet, pseudonym: wallet, canHost } });
  const token = randomBytes(32).toString('base64url'), now = new Date().toISOString();
  await redis.set(`session:${createHmac('sha256', secret).update(token).digest('hex')}`, JSON.stringify({ userId: user.id, wallet, createdAt: now, lastSeenAt: now }), 'EX', 7200);
  const call = async (method: string, path: string, body?: unknown, expected = [200, 201, 202]) => {
    const response = await fetch(base + path, { method, headers: { cookie: `gpubnb_session=${token}`, ...(body === undefined ? {} : { 'content-type': 'application/json' }) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
    const text = await response.text();
    assert.ok(expected.includes(response.status), `${method} ${path} -> ${response.status} ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
  };
  return { user, call, token };
}
type Account = Awaited<ReturnType<typeof account>>;

let failed = false;
try {
  await new Promise<void>(resolve => proxy.listen(TLS_PORT, '::1', resolve)); // Windows tries ::1 first for localhost and loses 2 s per request otherwise.
  const first = startApi();
  await healthy();
  const owner = await account('owner', true), renter = await account('renter', false);

  // The agent links and reports exactly as an installed Host does.
  writeFileSync(join(configDir, 'config.json'), JSON.stringify({}));
  await python(['setup', '--api-url', base], true); // Exits 1 until the machine is linked.
  const patch = (values: object) => {
    const path = join(configDir, 'config.json');
    writeFileSync(path, JSON.stringify({ ...JSON.parse(readFileSync(path, 'utf8')), ...values }));
  };
  patch({ apiUrl: base, caFile: join(workdir, 'tls/cert.pem'), intervalSeconds: process.env.IDLE_STUDY ? 30 : 5, computeLifecycleEnabled: true, computeBatchImage: `${repository}@${digest}`, gamingDirectLink: Boolean(process.env.DIRECT_LINK_LIB),
    ...(developerImage ? { workspaceImages: { developer: developerImage, ...Object.fromEntries(studioSpaces.map(space => [space, studioImage])), ...(gamingImage ? { gaming: gamingImage } : {}) } } : {}) });
  const { code } = await owner.call('POST', '/machines/link-code', {});
  await python(['link', code]);
  const machine = await db.machine.findFirstOrThrow({ where: { ownerId: owner.user.id } });
  first.kill();
  await new Promise(resolve => first.once('exit', resolve));
  let site = startApi(machine.id);
  await healthy();
  startAgent();
  const accelerator = await until('GPU reported by the agent', 90, () => db.accelerator.findFirst({ where: { machineId: machine.id } }));
  say(`agent linked, reports ${accelerator.model} driver ${accelerator.driverVersion}`);
  assert.equal(accelerator.hardwareUuid.toLowerCase(), gpuUuid!.toLowerCase());
  // The separate GPU diagnostic already passed on this machine; it is not what is tested here.
  await db.machine.update({ where: { id: machine.id }, data: { lastCudaProbeOk: true, verifiedAt: new Date() } });
  await db.accelerator.update({ where: { id: accelerator.id }, data: { isolationVerified: true, verifiedAt: new Date() } });
  const listing = await until('listing published', 60, () => createExactGpuListing(db, { ownerId: owner.user.id, machineId: machine.id, acceleratorId: accelerator.id,
    title: 'GTX 1650 - essai local', description: 'Essai physique local de la location gratuite', hourlySol: 0.01, now: new Date(), heartbeatStaleAfterSeconds: 300 })
    .catch(error => { say(`publication: ${error.message} ${JSON.stringify(error.details ?? {})}`); return null; }));

  if (process.env.IDLE_STUDY) { const before = served; await sleep(60_000); say(`site with an idle owner: ${((served - before) * 43_200 / 1e9).toFixed(2)} GB a month`); }

  const card = () => db.miningResource.findFirstOrThrow({ where: { machineId: machine.id, kind: 'GPU' }, select: { activeRentalId: true, quarantined: true } });
  const phase = async (id: string) => (await db.workspaceSession.findUniqueOrThrow({ where: { id } })).status;
  async function rent(): Promise<string> {
    const wanted = await renter.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 5 });
    if (wanted.status === 'PENDING') await owner.call('POST', `/staging/free-rental-requests/${wanted.id}/decision`, { decision: 'ACCEPT' });
    const mine = (await renter.call('GET', '/staging/free-rental-requests')).requests[0];
    assert.equal(mine.status, 'ACCEPTED');
    const id = mine.session.id as string;
    say('  request accepted, session created');
    await until('GPU proven ready by the agent', 120, async () => await phase(id) === 'READY');
    say('  READY (proof computed on the card)');
    const session = await until('slot open', 30, () => renter.call('POST', `/workspace-sessions/${id}/compute-activate`, {}, [200, 409]).then(value => value.status === 'RUNNING' && value));
    assert.equal(Date.parse(session.expiresAt) - Date.parse(session.startedAt), 300_000);
    say('  RUNNING, full five minutes granted');
    return id;
  }
  async function compute(id: string, who: Account = renter) {
    const a = Array.from({ length: 4096 }, () => Math.floor(Math.random() * 2e6) - 1e6), b = a.map(() => Math.floor(Math.random() * 2e6) - 1e6);
    const job = await who.call('POST', `/workspace-sessions/${id}/compute-batches`, { operation: 'vector-add-i32', a, b });
    const done = await until('GPU result', 90, async () => (await who.call('GET', `/workspace-sessions/${id}/compute-batches`)).jobs
      .find((row: { id: string; status: string }) => row.id === job.id && ['COMPLETED', 'FAILED', 'QUARANTINED', 'CANCELLED', 'TIMED_OUT'].includes(row.status)));
    assert.equal(done.status, 'COMPLETED', JSON.stringify(done).slice(0, 400));
    assert.deepEqual(JSON.parse(done.result.metrics.valuesJson), a.map((value, index) => value + b[index]!));
    say(`  4096 additions computed on the GPU and verified (${done.result.metrics.gpuMemoryBytes} bytes of GPU buffers)`);
  }
  async function released(id: string) {
    await until('verified release', 120, async () => await phase(id) === 'COMPLETED');
    await until('card released', 60, async () => (await card()).activeRentalId === null);
    const state = await card();
    assert.deepEqual(state, { activeRentalId: null, quarantined: false });
    assert.equal((await db.machine.findUniqueOrThrow({ where: { id: machine.id } })).moderationStatus, 'CLEAR');
    const label = createHash('sha256').update(id).digest('hex');
    assert.equal(execFileSync('docker', ['ps', '-aq', '--filter', `label=io.gpubnb.compute.session=${label}`], { encoding: 'utf8' }).trim(), '');
    say('  cleaned, card released');
  }

  // The Gaming space: the leased card draws, Internet passes, the owner's network does not, and a
  // real browser receives picture, sound and measurements through the whole relay.
  async function gaming(id: string, bookingId: string, link: string, inside: (command: string) => string, index: number, space: string) {
    const container = () => execFileSync('docker', ['ps', '--filter', 'name=^essai-gpubnb-dev-', '--format', '{{.Names}}'], { encoding: 'utf8' }).split(/\s+/).find(name => name && !name.includes('proxy'))!;
    const reach = (target: string) => inside(`timeout 4 bash -c '</dev/tcp/${target}' 2>/dev/null && echo open || echo closed`);
    assert.match(inside('DISPLAY=:1 glxinfo -B | grep "renderer string"'), /D3D12 \(NVIDIA/);
    // The owner's own line may be down for a moment: it is asked again, and said.
    for (let turn = 1; reach('store.steampowered.com/443') !== 'open'; turn += 1) { assert.ok(turn < 8, 'no Internet in the space'); say(`  no Internet yet (${turn})`); await sleep(5000); }
    for (const target of ['host.docker.internal/445', '172.17.0.1/80', '192.168.1.1/80', '192.168.1.254/80', '169.254.169.254/80']) assert.equal(reach(target), 'closed', target);
    say('  leased card draws; Internet open, home network closed');
    rmSync(join(workdir, `chrome-${index}`), { recursive: true, force: true }); // a new renter: nothing is remembered
    const disk = join(workdir, `files-${index}`), settings = join(workdir, `chrome-${index}`, 'Default'); // never the owner's own downloads
    rmSync(disk, { recursive: true, force: true }); mkdirSync(disk); mkdirSync(settings, { recursive: true });
    writeFileSync(join(settings, 'Preferences'), JSON.stringify({ download: { default_directory: disk, prompt_for_download: false } }));
    const chrome = spawn(process.env.CHROME_BIN!, ['--headless=new', '--no-first-run', '--ignore-certificate-errors', '--window-size=1400,900',
      '--remote-debugging-port=9333', `--user-data-dir=${join(workdir, `chrome-${index}`)}`, link], { stdio: 'ignore' });
    children.push(chrome);
    await until('browser', 30, async () => (await fetch('http://127.0.0.1:9333/json/version').catch(() => null))?.ok);
    const ask = async (method: string, params: object = {}) => {
      const [tab] = (await (await fetch('http://127.0.0.1:9333/json/list')).json() as { type: string; webSocketDebuggerUrl: string }[]).filter(row => row.type === 'page');
      return new Promise<any>((resolve, reject) => {
        const devtools = new WebSocket(tab!.webSocketDebuggerUrl);
        devtools.onopen = () => devtools.send(JSON.stringify({ id: 1, method, params }));
        devtools.onmessage = event => { const answer = JSON.parse(String(event.data)); if (answer.id === 1) { devtools.close(); resolve(answer.result); } };
        devtools.onerror = () => reject(new Error(method));
      });
    };
    const page = async (expression: string) => (await ask('Runtime.evaluate', { expression, returnByValue: true, userGesture: true })).result?.value;
    const measure = () => page("document.querySelector('#mesure')?.textContent ?? ''") as Promise<string>;
    const opened = Date.now();
    if (process.env.DIRECT_LINK_LIB) { // folder with agent/requirements-direct.txt: the owner allows it, the renter accepts it
      await until('choice shown', 60, async () => await page("document.querySelector('#choix')?.hidden === false"));
      assert.equal(await phase(id), 'READY', 'nothing starts before the renter has chosen');
      // A renter who stops their page from telling the site that the rental starts: the owner's computer tells it.
      if (space === 'audio') await page('window.WebSocket = class { static OPEN = 1; send() {} close() {} }; 1');
      await page("document.querySelector('#accepter').click()");
    }
    await until('desktop and delay shown', 60, async () => (process.env.DIRECT_LINK_LIB ? /\d+ ms · direct$/ : /\d+ ms/).test(await measure()));
    say(`  desktop shown in a real browser after ${Math.round((Date.now() - opened) / 1000)} s`);
    await page("document.querySelector('#son').click()");
    const finish = async () => {
      chrome.kill();
      await renter.call('POST', `/workspace-sessions/${id}/stop`, {});
      await released(id);
      await until('allocation released', 60, async () => await db.acceleratorAllocation.count({ where: { bookingId, status: 'RELEASED' } }) === 1);
      for (const command of [['ps', '-aq'], ['volume', 'ls', '-q'], ['network', 'ls', '-q']]) {
        assert.equal(execFileSync('docker', [...command, '--filter', 'name=^essai-gpubnb-'], { encoding: 'utf8' }).trim().split('\n').filter(Boolean).length <= (command[0] === 'network' ? 1 : 0), true, command.join(' '));
      }
      await until('card rentable again', 10, async () => (await db.machine.findUniqueOrThrow({ where: { id: machine.id } })).operational === 'AVAILABLE');
      say('  space, guard and files erased, card rentable again');
    };
    if (space !== 'gaming') {
      // As a person does, with real clicks: install Firefox, the first of the list, accept the notice, open it.
      const click = (x: number, y: number) => inside(`cd /tmp && DISPLAY=:1 python3 -c "import ctypes as c,time;x=c.CDLL('libX11.so.6');t=c.CDLL('libXtst.so.6');x.XOpenDisplay.restype=c.c_void_p;d=c.c_void_p(x.XOpenDisplay(None));t.XTestFakeMotionEvent(d,0,${x},${y},0);x.XSync(d,0);time.sleep(0.3);t.XTestFakeButtonEvent(d,1,1,0);t.XTestFakeButtonEvent(d,1,0,50);x.XSync(d,0)"`);
      const windows = () => inside('DISPLAY=:1 xwininfo -root -tree');
      const title = `Espace ${{ creator: 'Création', video: 'Vidéo', audio: 'Audio', developer: 'Code', data: 'Données', ai: 'IA', 'security-lab': 'Sécurité', mobile: 'Mobile', cad: 'Plans 3D' }[space] ?? 'Bureau'} GPUunion`;
      await until('list of programs', 30, async () => windows().includes(title));
      if (process.env.DIRECT_LINK_LIB) assert.equal(await page("document.querySelector('#telephone').hidden"), space !== 'mobile', 'the phone is for the Mobile space');
      click(689, 171);
      const notice = await until('notice', 10, async () => /"Installer Firefox".*?(\d+)x(\d+)\+\d+\+\d+\s+\+(\d+)\+(\d+)/.exec(windows()));
      const [, width, height, left, top] = notice.map(Number);
      const asked = Date.now();
      click(left! + Math.round(width! * 0.35), top! + height! - 22);
      await until('Firefox installed', 180, async () => inside('ls ~/logiciels 2>/dev/null; true').split(/\s+/).includes('firefox'));
      say(`  ${title}: Firefox downloaded from Mozilla, checked and installed in ${Math.round((Date.now() - asked) / 1000)} s`);
      await page('window.showSaveFilePicker = undefined; 1'); // nobody can answer a window of Windows here: a plain download
      // A file saved in the space reaches the renter's browser, by the button beside its name, and the picture goes on.
      inside('head -c 30000000 /dev/urandom > ~/Enregistrer/essai.bin');
      await sleep(7000); click(1054, 170);
      const sent = Date.now();
      await until('file received', 60, async () => /essai\.bin.*arrivé/.test(await page("document.querySelector('#fichiers').textContent")));
      say(`  file of 30 MB received in ${((Date.now() - sent) / 1000).toFixed(1)} s; link: ${await measure()}`);
      // The page's word is not enough: the file is looked for on the disk, as the renter does.
      await page("document.querySelector('#fichiers a').click()");
      await until('file on the disk', 20, async () => existsSync(join(disk, 'essai.bin')) && statSync(join(disk, 'essai.bin')).size === 30_000_000);
      say('  file found whole on the disk of the renter');
      await sleep(2000); click(689, 171);
      await until('Firefox shown', 60, async () => /"[^"]*Mozilla Firefox": \("Navigator"/.test(windows()));
      const rates: string[] = [];
      for (let second = 0; second < 20; second += 1) { await sleep(1000); rates.push(await measure()); }
      say(`  Firefox open; link: ${rates.at(-1)}`);
      if (process.env.DIRECT_LINK_LIB) assert.match(rates.at(-1)!, /direct$/);
      assert.equal(inside('grep -c "signal 11" /tmp/firefox.log; true'), '0');
      writeFileSync(join(workdir, `space-${index}-${space}.png`), Buffer.from((await ask('Page.captureScreenshot')).data as string, 'base64'));
      assert.equal(await phase(id), 'RUNNING');
      await finish();
      return;
    }
    say(`  menu: ${inside('DISPLAY=:1 xwininfo -name "Espace Gaming GPUunion" | grep -E "Width|Map State" | tr -s " \\n" " "; true')}`); // sometimes never shown
    // As a person does: the free game's button, on the space's own desktop (window at 41,60; second button).
    inside('cd /tmp && DISPLAY=:1 python3 -c "import ctypes as c,time;x=c.CDLL(\'libX11.so.6\');t=c.CDLL(\'libXtst.so.6\');x.XOpenDisplay.restype=c.c_void_p;d=c.c_void_p(x.XOpenDisplay(None));t.XTestFakeMotionEvent(d,0,250,265,0);x.XSync(d,0);time.sleep(0.3);t.XTestFakeButtonEvent(d,1,1,0);t.XTestFakeButtonEvent(d,1,0,50);x.XSync(d,0)"');
    // The game is refused its window about every second time and is started again; a slow computer needs longer.
    const clicked = Date.now();
    await until('free game on screen', 90, async () => Number.parseInt(await measure(), 10) > 0 && /etr/.test(inside('pgrep -a etr || true')))
      .catch(error => { say(`  ${error.message}: ${inside('ps -eo pid,etimes,stat,args | grep [e]tr; tail -c 300 /tmp/gpubnb-launcher.log; true')}`); throw error; });
    say(`  free game shown after ${Math.round((Date.now() - clicked) / 1000)} s`);
    await sleep(5000);
    const seen: string[] = [];
    for (let turn = 0; turn < 8; turn++) { await sleep(2100); seen.push(await measure()); }
    say(`  game running: ${seen.join(' | ')} | ${await page("document.querySelector('#mesure').title")}`);
    if (process.env.DELAY_STUDY) { // where the delay comes from: ten questions a second through the relay, and the same inside the space
      const outside = (...command: string[]) => new Promise<string>(resolve => execFile('docker', command, { encoding: 'utf8' }, (_error, out) => resolve(out))); // never blocks the line below
      const throttled = async () => (await outside('exec', container(), 'awk', "/nr_periods|nr_throttled|throttled_usec|usage_usec/{print $2}", '/sys/fs/cgroup/cpu.stat')).split(/\s+/).map(Number);
      await page(`(() => { const u = new URL('websockify?token=souris', location.href); u.protocol = 'wss:'; const w = new WebSocket(u); w.binaryType = 'arraybuffer';
        window.study = []; w.onmessage = e => { for (const l of new TextDecoder().decode(e.data).split('\\n')) if (l.startsWith('p ')) window.study.push(Math.round(performance.now()) - Number(l.slice(2))); };
        setInterval(() => { if (w.readyState === 1) w.send(new TextEncoder().encode('p ' + Math.round(performance.now()) + '\\n')); }, 100); })()`);
      const spread = (values: number[]) => { const v = [...values].sort((x, y) => x - y), at = (part: number) => v[Math.floor((v.length - 1) * part)]; return `n=${v.length} median ${at(0.5)} p90 ${at(0.9)} p99 ${at(0.99)} max ${at(1)} ms`; };
      for (const step of process.env.DELAY_STUDY.split(',')) { // "auto", "6000", or "auto@FOLDER" to try another gpubnb_flow.py and picture.py in the same game
        const [setting, file] = step.split('@') as [string, string?];
        if (file) {
          // The space is read-only: the other version runs from /tmp in place of the one that was kept alive.
          execFileSync('docker', ['exec', '-i', container(), 'bash', '-c', `mkdir -p /tmp/essai; tar xf - -C /tmp/essai; mv /tmp/essai/picture.py /tmp/essai/gpubnb-picture
for p in $(pgrep -f '^python3 .*/gpubnb-picture$'); do q=$(ps -o ppid= -p $p | tr -d ' '); [ "$q" = 1 ] || kill $q; kill $p; done
sleep 1; cd /tmp/essai; DISPLAY=:1 setsid nohup python3 /tmp/essai/gpubnb-picture >/tmp/essai/log 2>&1 </dev/null &`], { input: execFileSync('tar', ['cf', '-', '-C', file, 'gpubnb_flow.py', 'picture.py']) });
          await sleep(6000);
        }
        await page(`(() => { const q = document.querySelector('#qualite'); if (![...q.options].some(o => o.value === '${setting}')) q.add(new Option('${setting}', '${setting}')); q.value = '${setting}'; q.dispatchEvent(new Event('change')); })()`);
        await sleep(3000);
        await page('window.study.length = 0');
        const before = await throttled(), sentBefore = uploaded, shown: string[] = [], at = Date.now();
        const local = new Promise<string>(resolve => execFile('docker', ['exec', container(), 'python3', '-c', `
import socket,time
s=socket.create_connection(("127.0.0.1",5903));f=s.makefile("rb");r=[]
for _ in range(200):
    a=time.monotonic();s.sendall(b"p 1\\n");f.readline();r.append((time.monotonic()-a)*1000);time.sleep(.1)
print(" ".join(str(round(x,1)) for x in r))`], { encoding: 'utf8' }, (error, out) => resolve(error ? '' : out)));
        for (let turn = 0; turn < 10; turn++) { await sleep(2100); shown.push(await measure()); }
        const relay = JSON.parse(await page('JSON.stringify(window.study)')) as number[], after = await throttled(), seconds = (Date.now() - at) / 1000, sent = Math.round((uploaded - sentBefore) * 8 / 1000 / seconds);
        const own = (await local).trim().split(/\s+/).map(Number);
        say(`  STUDY quality ${step.split('/').at(-1)}: ${sent} kbit/s sent | relay ${spread(relay)} | inside ${own.length > 1 ? spread(own) : 'none'} | processor ${((after[0]! - before[0]!) / 1e6 / seconds).toFixed(2)} cores, held back in ${after[2]! - before[2]!} of ${after[1]! - before[1]!} periods, ${Math.round((after[3]! - before[3]!) / 1000)} ms`);
        say(`    ${shown.map(text => text.replace(' images/s · ', '/')).join(' | ')}`);
        writeFileSync(join(workdir, `delay-${process.env.DELAY_STUDY.split(',').indexOf(step)}.json`), JSON.stringify({ relay, own }));
      }
    }
    if (process.env.CUT_STUDY) {
      // Only the pictures and the answers that really arrive count: the page is told nothing.
      await page(`(() => { const old = CanvasRenderingContext2D.prototype.drawImage; window.pictures = [];
        CanvasRenderingContext2D.prototype.drawImage = function (...all) { window.pictures.push(Date.now()); return old.apply(this, all); }; })()`);
      for (const [side, seconds] of [['renter', 5], ['renter', 15], ['owner', 5], ['owner', 15], ['owner', 40]] as ['renter' | 'owner', number][]) {
        await sleep(4000);
        cut[side] = true; for (const silence of wires[side]) silence();
        const cutAt = Date.now();
        await sleep(seconds * 1000);
        cut[side] = false;
        const back = Date.now();
        const first = () => page(`(() => { const p = window.pictures; for (let i = p.length - 1; i > 0; i--) if (p[i] - p[i - 1] > ${seconds * 1000 - 1500} && p[i] > ${cutAt}) return p[i]; return 0; })()`) as Promise<number>;
        await until(`picture back after ${side} cut`, 90, async () => await first() > 0);
        say(`  CUT ${side} ${seconds} s: picture back ${((await first() - back) / 1000).toFixed(1)} s after the network | ${await page("document.querySelector('#etat').hidden ? '' : document.querySelector('#etat').textContent")}`);
      }
    }
    if (process.env.DIRECT_LINK_LIB) {
      await until('rental started', 20, async () => await phase(id) === 'RUNNING');
      const before = served;
      await sleep(20_000);
      say(`  site while playing: ${((served - before) * 180 / 1e6).toFixed(1)} MB an hour`);
      site.kill();
      const alone: string[] = [];
      for (let turn = 0; turn < 10; turn++) { await sleep(2100); alone.push(await measure()); }
      say(`  site stopped for 21 s: ${alone.join(' | ')}`);
      assert.ok(alone.every(text => /^\d+ images.*direct$/.test(text)), 'the game must go on without the site');
      site = startApi(machine.id);
      await healthy();
      await sleep(5000);
      // The link itself is lost: another one opens by itself.
      const lostAt = Date.now();
      // The page writes its state every two seconds and the link can come back sooner: the new link itself is counted.
      await page("window.links = 0; const Link = RTCPeerConnection; window.RTCPeerConnection = function (...given) { window.links += 1; return new Link(...given); }; window.dispatchEvent(new Event('online'))");
      await until('a new direct link', 15, async () => await page('window.links') > 0);
      await sleep(2500);
      await until('direct link and sound again', 60, async () => /^\d+ images.*direct$/.test(await measure()) && await page("document.querySelector('#son').textContent") === 'Couper le son');
      say(`  direct link cut: back by itself after ${Math.round((Date.now() - lostAt) / 1000)} s; sound: ${await page("document.querySelector('#son').textContent")}`);
      // The two computers can no longer reach each other: the site takes over alone, then gives back.
      await page("window.realLink = RTCPeerConnection; window.RTCPeerConnection = function () { throw new Error('no way'); }; window.dispatchEvent(new Event('online'))");
      const blockedAt = Date.now();
      await until('rescue by the site', 60, async () => /^\d+ images.*secours$/.test(await measure()));
      say(`  direct link impossible: rescue by the site after ${Math.round((Date.now() - blockedAt) / 1000)} s`);
      await page("window.RTCPeerConnection = window.realLink; document.querySelector('#direct').click()");
      await until('direct link after the rescue', 60, async () => /^\d+ images.*direct$/.test(await measure()));
      say(`  direct link possible again: ${await measure()}`);
    }
    say(`  sound: ${await page("document.querySelector('#son').textContent")}`);
    writeFileSync(join(workdir, `space-${index}-gaming.png`), Buffer.from((await ask('Page.captureScreenshot')).data as string, 'base64'));
    assert.ok(seen.some(text => Number.parseInt(text, 10) > 0), 'no picture reached the browser');
    assert.equal(await phase(id), 'RUNNING');
    await finish();
  }

  // Refusals first: closed listing, and an owner renting the own card.
  await renter.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 5 }, [409]);
  await owner.call('PUT', `/staging/free-rental-listings/${listing.id}/opt-in`, { enabled: true });
  await owner.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 5 }, [409]);
  await renter.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 4 }, [400]);
  await renter.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 1601 }, [400]);
  assert.equal((await renter.call('GET', `/rental/listings/${listing.id}/workspaces`)).freeRentalRequests, true);

  if (scenarios.includes('stop')) {
    say('SCENARIO renter stops early');
    const id = await rent();
    await compute(id);
    await owner.call('POST', `/workspace-sessions/${id}/compute-batches`, { operation: 'vector-add-i32', a: [1], b: [2] }, [409]);
    await renter.call('POST', `/workspace-sessions/${id}/stop`, {});
    await released(id);
  }
  if (scenarios.includes('developer')) {
    // The first rental needs the owner's click; the second is automatic.
    for (const [index, space] of (process.env.SPACES?.split(',') ?? ['developer', 'developer', ...studioSpaces]).entries()) {
      const automatic = index > 0 && !screens.includes(space);
      say(`SCENARIO ${space}, ${automatic ? 'same renter again' : 'first time'}`);
      const asked = await renter.call('POST', `/staging/free-rental-listings/${listing.id}/requests`, { durationMinutes: 5, space });
      assert.equal(asked.status, automatic ? 'ACCEPTED' : 'PENDING');
      const { bookingId } = automatic ? asked : await owner.call('POST', `/staging/free-rental-requests/${asked.id}/decision`, { decision: 'ACCEPT' });
      const { id } = await db.workspaceSession.findFirstOrThrow({ where: { bookingId } });
      // Like the page: watch until the editor answers, then ask once for the opening link.
      await until('editor reachable', 300, () => sleep(3000).then(() => renter.call('GET', `/bookings/${bookingId}/workspace`)).then(space => space.canOpen));
      const access = await renter.call('POST', `/bookings/${bookingId}/workspace/access`, {});
      say('  READY, the renter has an opening link');
      await owner.call('POST', `/bookings/${bookingId}/workspace/access`, {}, [403, 404]);
      const container = execFileSync('docker', ['ps', '--filter', 'name=^essai-gpubnb-dev-', '--format', '{{.Names}}'], { encoding: 'utf8' }).split(/\s+/).find(name => name && !name.includes('proxy'))!;
      const inside = (command: string) => execFileSync('docker', ['exec', container, 'bash', '-c', command], { encoding: 'utf8' }).trim();
      if (screens.includes(space)) { await gaming(id, bookingId, base + access.openPath, inside, index, space); continue; }
      const usesCard = space === 'developer' || space === 'ai';
      assert.equal(inside('nvidia-smi -L 2>/dev/null || true').toLowerCase().includes(gpuUuid!.toLowerCase()), usesCard);
      if (space !== 'developer') say(`  example: ${inside('cd /workspace && python3 essai.py').split('\n').at(-1)}`);
      assert.equal(inside('curl -sm 5 https://1.1.1.1 >/dev/null 2>&1 && echo open || echo closed'), 'closed');
      assert.equal(inside('curl -sm 5 http://host.docker.internal >/dev/null 2>&1 && echo open || echo closed'), 'closed');
      assert.equal(inside('find / -xdev -iname "*copilot*" -not -path "/proc/*" 2>/dev/null | head -1'), '');
      say(`  ${usesCard ? 'leased card visible' : 'card not attached'}, no Internet, no Copilot`);
      const chrome = spawn(process.env.CHROME_BIN!, ['--headless=new', '--disable-gpu', '--no-first-run', '--ignore-certificate-errors', '--window-size=1400,900',
        '--remote-debugging-port=9333', `--user-data-dir=${join(workdir, `chrome-${index}`)}`, 'about:blank'], { stdio: 'ignore' });
      children.push(chrome);
      await until('browser', 30, async () => (await fetch('http://127.0.0.1:9333/json/version').catch(() => null))?.ok);
      const smoke = join(apiDir, '..', '..', 'workspaces', 'developer', 'browser-smoke-test.mjs');
      await new Promise<void>((resolve, reject) => execFile(process.execPath, [smoke, 'http://127.0.0.1:9333', base + access.openPath, join(workdir, 'editor.html')],
        { encoding: 'utf8', maxBuffer: 64 << 20 }, (error, _out, details) => { writeFileSync(join(workdir, 'browser.log'), details); return error ? reject(new Error(`browser: ${details.trim().split('\n').at(-1)}`)) : resolve(); }));
      const [tab] = (await (await fetch('http://127.0.0.1:9333/json/list')).json() as { type: string; webSocketDebuggerUrl: string }[]).filter(row => row.type === 'page');
      const ask = (method: string, params: object = {}) => new Promise<any>((resolve, reject) => {
        const devtools = new WebSocket(tab!.webSocketDebuggerUrl);
        devtools.onopen = () => devtools.send(JSON.stringify({ id: 1, method, params }));
        devtools.onmessage = event => { const answer = JSON.parse(String(event.data)); if (answer.id === 1) { devtools.close(); resolve(answer.result); } };
        devtools.onerror = () => reject(new Error(method));
      });
      if (space !== 'developer') {
        // The renter must land on the instructions with the example started in a terminal.
        await until('instructions shown and example started', 180, async () => {
          const shown = await ask('Runtime.evaluate', { expression: "Boolean(document.querySelector('iframe.webview.ready'))", returnByValue: true });
          return shown.result.value && inside('ls /dev/pts').split(/\s+/).includes('0');
        });
        await sleep(20_000);
        say('  instructions shown, example started by itself');
      }
      const picture = (await ask('Page.captureScreenshot')).data as string;
      writeFileSync(join(workdir, `space-${index}-${space}.png`), Buffer.from(picture, 'base64'));
      const session = await db.workspaceSession.findUniqueOrThrow({ where: { id } });
      assert.equal(session.status, 'RUNNING');
      assert.equal(session.expiresAt.getTime() - session.startedAt!.getTime(), 300_000);
      say(`  VS Code open in a real browser after ${readFileSync(join(workdir, 'browser.log'), 'utf8').match(/workbench_seconds=(\d+)/)![1]} s, full five minutes granted`);
      chrome.kill();
      await renter.call('POST', `/workspace-sessions/${id}/stop`, {});
      await released(id);
      await until('allocation released', 60, async () => await db.acceleratorAllocation.count({ where: { bookingId, status: 'RELEASED' } }) === 1);
      assert.equal(execFileSync('docker', ['ps', '-aq', '--filter', 'name=^essai-gpubnb-dev-'], { encoding: 'utf8' }).trim(), '');
      assert.equal(execFileSync('docker', ['volume', 'ls', '-q', '--filter', 'name=^essai-gpubnb-'], { encoding: 'utf8' }).trim(), '');
      say('  containers and files erased, card rentable again');
    }
    say('SCENARIO calculation right after VS Code');
    const id = await rent();
    await compute(id);
    await renter.call('POST', `/workspace-sessions/${id}/stop`, {});
    await released(id);
  }
  if (scenarios.includes('outage')) {
    say('SCENARIO agent killed for 45 s, then owner stops; same card rented again');
    const id = await rent();
    await killAgent();
    say('  agent killed');
    await sleep(45_000);
    startAgent();
    say('  agent restarted');
    await sleep(15_000);
    await compute(id);
    await owner.call('POST', `/workspace-sessions/${id}/stop`, {});
    await released(id);
  }
  if (scenarios.includes('expiry')) {
    say('SCENARIO normal expiry after five minutes');
    const id = await rent();
    await compute(id);
    const { expiresAt } = await db.workspaceSession.findUniqueOrThrow({ where: { id } });
    const left = (seconds: number) => sleep(Math.max(0, expiresAt.getTime() - seconds * 1000 - Date.now()));
    await left(100);
    await compute(id);
    // No calculation may start in the last 40 seconds: it could outlive the session.
    await left(30);
    assert.equal(await phase(id), 'RUNNING');
    await renter.call('POST', `/workspace-sessions/${id}/compute-batches`, { operation: 'vector-add-i32', a: [1], b: [2] }, [409]);
    say('  late calculation refused, session still open');
    await released(id);
    const { endedAt } = await db.workspaceSession.findUniqueOrThrow({ where: { id } });
    assert.ok(endedAt! >= expiresAt, 'the session must not end before its full duration');
  }
  assert.equal(await db.payment.count({ where: { booking: { listingId: listing.id } } }), 0);
  assert.equal(await db.booking.count({ where: { listingId: listing.id, OR: [{ quotedLamports: { not: 0 } }, { depositSignature: { not: null } }] } }), 0);
  say('PASS: no payment, no deposit, every scenario released the card');
  if (scenarios.includes('serve')) {
    writeFileSync(join(workdir, 'serve.json'), JSON.stringify({ listing: listing.id, owner: owner.token, renter: renter.token, api: `http://localhost:${API_PORT}` }));
    say('serving');
    await sleep(30 * 60_000);
  }
} catch (error) {
  failed = true;
  console.error(error);
  const sessions = await db.workspaceSession.findMany({ orderBy: { createdAt: 'desc' }, take: 2, select: { id: true, status: true, preparationStep: true, connectionMetadata: true } });
  console.error(JSON.stringify(sessions));
} finally {
  if (agent) await killAgent();
  for (const child of children) child.kill();
  proxy.close();
  await redis.quit();
  await db.$disconnect();
  process.exit(failed ? 1 : 0);
}
