import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {performance} from 'node:perf_hooks';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';

const run = fileURLToPath(new URL('./run.mjs', import.meta.url));
const [codeImage, browserImage] = process.argv.slice(2);
function start(profile, image) {
  return spawn(process.execPath, [run, profile, image], {stdio: ['pipe', 'pipe', 'inherit']});
}
async function execute(profile, source) {
  const child = start(profile, codeImage);
  const exit = new Promise(resolve => child.once('close', resolve));
  let output = '';
  child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
  child.stdin.end(source);
  const code = await exit;
  return {code, ...JSON.parse(output)};
}
const timings = [];
for (let run = 0; run < 3; run++) {
  const started = performance.now();
  const computation = await execute('python', [
    'import os, socket',
    'assert os.geteuid() == 65532',
    'assert {name for _, name in socket.if_nameindex()} == {"lo"}',
    'assert not os.path.exists("/var/run/docker.sock")',
    'assert os.statvfs("/").f_flag & os.ST_RDONLY',
    'assert not os.path.exists("/tmp/proof.txt")',
    'with open("/tmp/proof.txt", "w") as out: out.write("private")',
    'print(sum(i * i for i in range(100)))',
  ].join('\n'));
  assert.deepEqual(computation, {code: 0, status: 'completed', exitCode: 0, stdout: '328350\n', stderr: ''});
  timings.push(Math.round(performance.now() - started));
}
console.log(JSON.stringify({qualification: 'code_three_isolated_runs', elapsedMs: timings}));
const javascript = await execute('javascript', 'console.log((10n ** 10n).toString());');
assert.equal(javascript.status, 'completed');
assert.equal(javascript.stdout, '10000000000\n');
assert.equal((await execute('python', 'raise SystemExit(7)')).exitCode, 7);
assert.equal((await execute('python', 'print("x" * (1024 * 1024))')).status, 'output_limit');
assert.equal((await execute('python', 'import time; time.sleep(45)')).status, 'time_limit');

const browser = start('browser', browserImage);
const browserExit = new Promise(resolve => browser.once('close', resolve));
const responses = createInterface({input: browser.stdout})[Symbol.asyncIterator]();
const write = message => browser.stdin.write(JSON.stringify(message) + '\n');
async function response() {
  const value = await responses.next();
  assert.equal(value.done, false, 'browser must respond');
  const event = JSON.parse(value.value);
  assert.notEqual(event.code, 'browser_unavailable_or_invalid_bundle');
  return event;
}
try {
  write({op: 'open', path: '/', documents: [
    {path: '/', html: '<title>Release</title><label for="query">Local note</label><input id="query"><a href="/details">Details</a><a href="https://www.example.org/">External</a>'},
    {path: '/details', html: '<title>Details</title><h1>Private browser document</h1>'},
  ]});
  assert.equal((await response()).type, 'ready');
  write({op: 'fill', label: 'Local note', text: 'This state lives in the session.'});
  assert.equal((await response()).title, 'Release');
  write({op: 'click', text: 'External'});
  assert.equal((await response()).code, 'action_failed');
  write({op: 'click', text: 'Details'});
  assert.equal((await response()).path, '/details');
  write({op: 'screenshot'});
  const image = await response();
  assert.equal(image.mime, 'image/jpeg');
  assert.equal(Buffer.from(image.data, 'base64').readUInt16BE(0), 0xffd8);
  browser.stdin.end(JSON.stringify({op: 'close'}) + '\n');
  assert.deepEqual(await response(), {type: 'session-end', status: 'completed', exitCode: 0});
  assert.equal(await browserExit, 0);
  console.log(JSON.stringify({qualification: 'chromium_private_navigation_and_capture'}));
} finally {
  if (browser.exitCode === null) browser.kill('SIGTERM');
}
