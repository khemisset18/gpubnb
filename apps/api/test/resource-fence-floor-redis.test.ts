import test from 'node:test';
import assert from 'node:assert/strict';
import { Redis } from 'ioredis';
import { acquireResourceLease, releaseResourceLease, resourceFenceKey, resourceLeaseKey } from '../src/resource-lease.js';

// Runs the real script: the in-memory fakes of the other tests do not execute Lua.
const url = process.env.REDIS_URL;

test('a fence never goes back after Redis lost its data', { skip: !url && 'REDIS_URL is not set' }, async () => {
  const redis = new Redis(url!, { maxRetriesPerRequest: 1 });
  const resourceId = `fence-floor-${process.pid}-${Date.now()}`;
  const keys = [resourceLeaseKey(resourceId), resourceFenceKey(resourceId)];
  const take = async (holderId: string) => {
    const result = await acquireResourceLease(redis, { resourceId, holderId, idempotencyKey: `${holderId}:key` });
    assert.equal(result.status, 'ACQUIRED');
    if (result.status !== 'ACQUIRED') throw new Error('unreachable');
    await releaseResourceLease(redis, result.lease);
    return BigInt(result.lease.fencingToken);
  };
  try {
    const first = await take('rental:first-session');
    const second = await take('rental:second-session');
    assert.ok(second > first, 'two leases of the same second stay ordered');

    await redis.del(...keys);
    await new Promise(resolve => setTimeout(resolve, 2100));
    const afterLoss = await take('rental:after-the-loss');
    assert.ok(afterLoss > second, 'the Host still accepts the next rental');

    // Counter already restarted from zero on a live server: it is lifted too.
    await redis.set(keys[1]!, '3');
    assert.ok((await take('rental:after-restart')) >= first);

    // A counter ahead of the clock keeps counting.
    await redis.set(keys[1]!, '9000000000');
    assert.equal(await take('rental:ahead-of-clock'), 9_000_000_001n);
  } finally {
    await redis.del(...keys);
    redis.disconnect();
  }
});
