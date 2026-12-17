import assert from 'node:assert/strict';
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import test from 'node:test';
import { importReviewPublicKey, verifyOpenRuntimeReview, type ReviewBinding, type ReviewContext } from '../src/open-runtime-evidence.js';

const { publicKey, privateKey } = generateKeyPairSync('ed25519');
const expected: ReviewBinding = {
  scope: 'rental', workspaceId: 'gaming', machineId: 'machine-1', acceleratorId: 'gpu-1',
  configurationSha256: 'a'.repeat(64), artifactSha256: 'b'.repeat(64), policySha256: 'c'.repeat(64),
};
const context: ReviewContext = {
  expected, requiredEvidence: ['license-review','physical-test'],
  trustedKeys: new Map([['reviewer',publicKey]]), revokedPayloadHashes: new Set(), nowMs: 2000,
};
const base = {
  schema: 1, binding: expected, issuedAtMs: 1000, expiresAtMs: 3000,
  evidence: [{ id:'license-review',sha256:'d'.repeat(64) }, { id:'physical-test',sha256:'e'.repeat(64) }],
};
const check = (v: unknown = base, ctx: ReviewContext = context, keyId = 'reviewer') => {
  const payload = Buffer.from(JSON.stringify(v));
  return verifyOpenRuntimeReview(payload,sign(null,payload,privateKey),keyId,ctx);
};

test('exact signed evidence is reviewable but cannot authorize commercial release', () => {
  assert.deepEqual(check(), { reviewPassed:true, commercialAuthorized:false, reason:'signed_review_verified_not_release_authority' });
  assert.equal(importReviewPublicKey(publicKey.export({type:'spki',format:'pem'}).toString()).asymmetricKeyType,'ed25519');
  assert.throws(() => importReviewPublicKey(privateKey.export({type:'pkcs8',format:'pem'}).toString()));
});
test('unsigned, modified, unknown and revoked evidence fails closed', () => {
  const p = Buffer.from(JSON.stringify(base)), sig = sign(null,p,privateKey);
  const tampered = Buffer.from(JSON.stringify({...base,expiresAtMs:4000}));
  assert.equal(verifyOpenRuntimeReview(tampered,sig,'reviewer',context).reviewPassed,false);
  assert.equal(verifyOpenRuntimeReview(p,Buffer.alloc(64),'reviewer',context).reviewPassed,false);
  assert.equal(check(base,context,'unknown').reviewPassed,false);
  assert.equal(check(base,{...context,revokedPayloadHashes:new Set([createHash('sha256').update(p).digest('hex')])}).reviewPassed,false);
});
test('review does not transfer across machine, workspace, GPU, artifacts or policy', () => {
  for (const changed of [{scope:'agentos'}, {workspaceId:'creator'}, {machineId:'machine-2'}, {acceleratorId:null},
    {configurationSha256:'f'.repeat(64)}, {artifactSha256:'f'.repeat(64)}, {policySha256:'f'.repeat(64)}]) {
    assert.equal(check({...base,binding:{...expected,...changed}}).reviewPassed,false);
  }
});
test('missing, duplicate, malformed and extra evidence is rejected', () => {
  for (const evidence of [[], [base.evidence[0]], [base.evidence[0],base.evidence[0]],
    [base.evidence[0],{id:'physical-test',sha256:'wrong'}],
    [...base.evidence,{id:'extra',sha256:'a'.repeat(64)}]]) {
    assert.equal(check({...base,evidence}).reviewPassed,false);
  }
  assert.equal(check(base,{...context,requiredEvidence:[]}).reviewPassed,false);
  assert.equal(check({...base,commercialAuthorized:true}).reviewPassed,false);
});
test('future, expired, excessively long and non-integer reviews are refused', () => {
  for (const changes of [{issuedAtMs:2001},{expiresAtMs:2000},{expiresAtMs:1000+31*86400000},{issuedAtMs:1.5}]) {
    assert.equal(check({...base,...changes}).reviewPassed,false);
  }
});
