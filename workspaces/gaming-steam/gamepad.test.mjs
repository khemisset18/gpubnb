import test from 'node:test';
import assert from 'node:assert/strict';
import { WindowsNativeGamepadBridge } from './gamepad.js';

test('the two triggers fire and aim, and both are let go when the controller leaves', () => {
  const sent = [], bridge = new WindowsNativeGamepadBridge({ key: () => true, pointerButton: (button, up) => { sent.push([button, up]); return true; }, mouseRelative() {} });
  const pad = (...down) => [{ connected: true, mapping: 'standard', index: 0, id: 'x', axes: [0, 0, 0, 0], buttons: Array.from({ length: 16 }, (_, index) => ({ pressed: down.includes(index) })) }];
  bridge.update(pad(7), 0); bridge.update(pad(7, 6), 20); bridge.update(pad(6), 40); bridge.update([], 60);
  assert.deepEqual(sent, [[0, false], [2, false], [0, true], [2, true]]);
});
