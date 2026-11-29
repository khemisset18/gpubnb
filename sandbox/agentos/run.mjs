import {execFile, spawn} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {promisify} from 'node:util';

const exec = promisify(execFile);
const profiles = {
  python: ['python3', '-I', '-B', '-'],
  javascript: ['node', '--input-type=module', '-'],
  browser: ['node', '/opt/agentos/browser.mjs'],
};
const [profile, image, ...extra] = process.argv.slice(2);
if (process.platform !== 'linux' || !Object.hasOwn(profiles, profile) ||
    !/^sha256:[0-9a-f]{64}$/.test(image ?? '') || extra.length) {
  console.error('Usage (Linux): node run.mjs python|javascript|browser sha256:LOCAL_IMAGE_ID');
  process.exit(2);
}
const browser = profile === 'browser';
const name = 'gpubnb-agentos-' + randomUUID();
const socket = ['--host', 'unix:///var/run/docker.sock'];
const env = {PATH: process.env.PATH, HOME: process.env.HOME};
const docker = args => exec('docker', [...socket, ...args], {
  env, timeout: 10000, maxBuffer: 65536,
});
const [entrypoint, ...args] = profiles[profile];
const controller = new AbortController();
let stopped;
function stop(reason) {
  stopped ??= reason;
  controller.abort();
}
process.once('SIGTERM', () => stop('cancelled'));
process.once('SIGINT', () => stop('cancelled'));
process.stdout.on('error', () => stop('output_closed'));
try {
  const {stdout} = await docker(['image', 'inspect', '--format', '{{json .Config.Volumes}}', image]);
  if (stdout.trim() !== 'null' && stdout.trim() !== '{}') throw new Error('image_volumes_denied');
  await docker(['create', '--pull=never', '--name', name, '--label', 'gpubnb.agentos.sandbox=true',
    '--runtime=runsc', '--interactive', '--read-only', '--network=none', '--cap-drop=ALL',
    '--security-opt=no-new-privileges:true', '--ipc=private', '--shm-size=128m', '--log-driver=none',
    '--user=65532:65532', '--cpus=1', '--memory=1g', '--memory-swap=1g', '--pids-limit=128',
    '--ulimit=nofile=1024:1024', '--ulimit=core=0:0', '--no-healthcheck',
    '--env=HOME=/tmp', '--env=PYTHONIOENCODING=utf-8', '--workdir=/tmp',
    '--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,mode=1777',
    '--entrypoint', entrypoint, image, ...args]);
  if (stopped) throw new Error(stopped);
  const child = spawn('docker', [...socket, 'start', '--attach', '--interactive', name], {
    env, signal: controller.signal, stdio: ['pipe', 'pipe', 'pipe'],
  });
  const streams = {stdout: [], stderr: []};
  let outputSize = 0;
  const maxOutput = browser ? 10 * 1024 * 1024 : 64 * 1024;
  const maxInput = browser ? 512 * 1024 : 64 * 1024;
  const timeout = setTimeout(() => stop('time_limit'), browser ? 90000 : 15000);
  let inputSize = 0;
  function forwardInput(chunk) {
    inputSize += chunk.length;
    if (inputSize > maxInput) {
      stop('input_limit');
    } else if (!child.stdin.write(chunk)) {
      process.stdin.pause();
    }
  }
  function closeInput() { child.stdin.end(); }
  child.stdin.on('error', () => { /* Container exit can close stdin during upload. */ });
  child.stdin.on('drain', () => process.stdin.resume());
  process.stdin.on('data', forwardInput);
  process.stdin.once('end', closeInput);
  for (const name of ['stdout', 'stderr']) {
    child[name].on('data', chunk => {
      outputSize += chunk.length;
      if (outputSize > maxOutput) return stop('output_limit');
      if (browser && name === 'stdout') {
        if (!process.stdout.write(chunk)) child.stdout.pause();
      } else {
        streams[name].push(chunk);
      }
    });
  }
  const resume = () => child.stdout.resume();
  process.stdout.on('drain', resume);
  let childError;
  child.on('error', error => { childError = error; });
  const exitCode = await new Promise(resolve => child.once('close', resolve));
  clearTimeout(timeout);
  process.stdin.removeListener('data', forwardInput);
  process.stdin.removeListener('end', closeInput);
  process.stdin.pause();
  process.stdout.removeListener('drain', resume);
  const result = {
    status: stopped ?? (childError ? 'runtime_unavailable' : exitCode === 0 ? 'completed' : 'failed'),
    exitCode,
  };
  if (!browser) {
    result.stdout = Buffer.concat(streams.stdout).toString('utf8');
    result.stderr = Buffer.concat(streams.stderr).toString('utf8');
  } else {
    result.type = 'session-end';
  }
  process.stdout.write(JSON.stringify(result) + '\n');
  process.exitCode = result.status === 'completed' ? 0 : 1;
} catch (error) {
  const status = stopped ?? (error.message === 'image_volumes_denied' ? error.message : 'runtime_unavailable');
  process.stdout.write(JSON.stringify({status, ...(browser ? {type: 'session-end'} : {})}) + '\n');
  process.exitCode = 1;
} finally {
  try {
    await docker(['rm', '--force', name]);
  } catch (error) {
    if (!String(error.stderr).includes('No such container')) {
      console.error('AgentOS sandbox cleanup could not be confirmed for ' + name);
      process.exitCode = 1;
    }
  }
}
