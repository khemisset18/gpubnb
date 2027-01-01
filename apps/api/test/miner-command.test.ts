import assert from 'node:assert/strict';
import test from 'node:test';
import { findProgram, readCommand } from '../../host-desktop/src/miner-command.js';

const pool = (text: string): string | undefined => readCommand(text)?.pool;

test('reads one command as typed in PowerShell', () => {
  assert.deepEqual(readCommand('.\\rigel.exe -a karlsenhashv2 -o stratum+tcp://kls.example.org:9020 -u karlsen:qq.pc'), {
    program: 'rigel.exe', options: '-a karlsenhashv2 -o stratum+tcp://kls.example.org:9020 -u karlsen:qq.pc', pool: 'stratum+tcp://kls.example.org:9020',
  });
  assert.equal(readCommand('& "C:\\my miner\\a.exe" -x')?.program, 'C:/my miner/a.exe');
  assert.equal(readCommand('./rigel-1.2/rigel.exe -x')?.program, 'rigel-1.2/rigel.exe');
  assert.equal(readCommand('.\\a.exe -a x `\n  -o p.example:3333 `\n  -u w')?.options, '-a x -o p.example:3333 -u w');
});

test('reads a whole .bat file, with its values and its loop', () => {
  const bat = '@echo off\r\nsetx GPU_MAX_HEAP_SIZE 100\r\nset POOL=ssl://eu.example.org:5555\r\nset "WALLET=abc"\r\ncd /d "%~dp0"\r\n:loop\r\nSRBMiner-MULTI.exe --algorithm randomx ^\r\n --pool %POOL% --wallet %WALLET%\r\ntimeout /t 5\r\ngoto loop\r\npause\r\n';
  assert.deepEqual(readCommand(bat), {
    program: 'SRBMiner-MULTI.exe', options: '--algorithm randomx --pool ssl://eu.example.org:5555 --wallet abc', pool: 'stratum+tcp://eu.example.org:5555',
  });
  assert.equal(readCommand('start "mine" /min miner.exe -a x')?.program, 'miner.exe');
});

test('several miners need a script, never a guess', () => {
  assert.equal(readCommand('a.exe -x\nb.exe -y'), null);
  assert.equal(readCommand('@echo off\npause'), null);
});

test('finds the server to check, whatever the protocol of the coin', () => {
  assert.equal(pool('m.exe --url https://rpc.example.org -k x'), 'stratum+tcp://rpc.example.org:443');
  assert.equal(pool('m.exe --rpc 127.0.0.1:18081'), 'stratum+tcp://127.0.0.1:18081');
  assert.equal(pool('m.exe daemon+tcp://localhost:4001'), 'stratum+tcp://localhost:4001');
  assert.equal(pool('m.exe -o stratum+ssl://wallet.pc@pool.example.org:443'), 'stratum+tcp://pool.example.org:443');
  assert.equal(pool('m.exe -c config.json'), '');
  assert.equal(pool('m.exe -v 1.2.3 -k abc'), '');
});

test('finds the miner inside its own folder', () => {
  const programs = ['rigel-1.2/rigel.exe', 'a/miner.exe', 'b/miner.exe', 'script-KLS.ps1'];
  assert.deepEqual(findProgram(programs, 'C:/x/Rigel'), ['rigel-1.2/rigel.exe']);
  assert.equal(findProgram(programs, 'miner.exe').length, 2);
  assert.deepEqual(findProgram(programs, 'b/miner.exe'), ['b/miner.exe']);
  assert.deepEqual(findProgram(programs, 'other.exe'), []);
});
