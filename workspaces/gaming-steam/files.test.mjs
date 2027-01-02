import test from 'node:test';
import assert from 'node:assert/strict';
import { Receiver } from './files.js';

const packet = (kind, data = new Uint8Array()) => {
  const whole = new Uint8Array(5 + data.length);
  new DataView(whole.buffer).setUint32(0, data.length + 1); whole[4] = kind.charCodeAt(0); whole.set(data, 5);
  return whole;
};
const about = (name, size) => packet('f', new TextEncoder().encode(JSON.stringify({ name, size })));
function page(most) {
  const saved = [], answers = [], told = [];
  const one = new Receiver({ answer: text => answers.push(text), save: (name, blob) => saved.push([name, blob]), tell: text => told.push(text), most });
  return { one, saved, answers, told };
}

test('a file cut in any way arrives whole, and each piece is answered', async () => {
  const { one, saved, answers, told } = page();
  const data = Uint8Array.from({ length: 70000 }, (_, index) => index % 251);
  const stream = Uint8Array.from([...about('Été.odt', data.length), ...packet('d', data.subarray(0, 40000)), ...packet('d', data.subarray(40000)), ...packet('e')]);
  for (let at = 0; at < stream.length; at += 999) one.push(stream.slice(at, at + 999));
  assert.equal(saved.length, 1);
  assert.equal(saved[0][0], 'Été.odt');
  assert.deepEqual(new Uint8Array(await saved[0][1].arrayBuffer()), data);
  assert.deepEqual(answers, ['a 40000\n', 'a 70000\n']);
  assert.match(told.at(-1), /téléchargements de votre ordinateur/);
});

test('a failure or a lost link saves nothing, and the next file works', () => {
  const { one, saved, told } = page();
  one.push(about('a', 10)); one.push(packet('d', new Uint8Array(4))); one.push(packet('x'));
  one.push(about('b', 10)); one.cut();
  assert.equal(saved.length, 0);
  assert.match(told.at(-1), /pas pu être téléchargé/);
  one.push(about('vide', 0)); one.push(packet('e'));
  assert.deepEqual(saved.map(([name, blob]) => [name, blob.size]), [['vide', 0]]);
});

test('a big file is refused when it would go through the site', () => {
  const { one, saved, answers } = page(() => 100);
  one.push(about('gros', 101)); one.push(packet('d', new Uint8Array(101))); one.push(packet('x'));
  assert.deepEqual([saved.length, answers], [0, ['s\n']]);
});
