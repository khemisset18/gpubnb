import assert from 'node:assert/strict';
import test from 'node:test';
import { inventoryLock } from '../../../scripts/open-runtime-inventory.mjs';
test('inventory reports unknown, declared and copyleft licenses without approval', () => {
  const report = inventoryLock(Buffer.from(JSON.stringify({packages:{
    '':{name:'root'}, 'node_modules/a':{version:'1',license:'MIT',integrity:'sha512-test'},
    'node_modules/b':{version:'2'}, 'node_modules/c':{version:'3',license:'LGPL-3.0-only',dev:true},
  }})), 'fixture');
  assert.equal(report.packageEntries,3);
  assert.equal(report.missingLicense,1);
  assert.equal(report.missingIntegrity,2);
  assert.equal(report.commercialAuthorized,false);
  assert.ok(report.packages.every(p=>p.review==='REQUIRED'));
  assert.equal(report.packages[2].devOnly,true);
  assert.match(report.sha256,/^[a-f0-9]{64}$/);
  assert.throws(()=>inventoryLock(Buffer.from('{}'),'invalid'));
});
