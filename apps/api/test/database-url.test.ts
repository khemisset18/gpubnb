import assert from 'node:assert/strict';
import test from 'node:test';
import { limitedDatabaseUrl } from '../src/database-url.js';

test('one server never takes all the connections of the database', () => {
  const plain = 'postgresql://postgres.abc:p%40ss%2Fw@db.example:5432/postgres';
  assert.equal(limitedDatabaseUrl(plain), `${plain}?connection_limit=5`);
  assert.equal(limitedDatabaseUrl(`${plain}?schema=public`), `${plain}?schema=public&connection_limit=5`);
  assert.equal(limitedDatabaseUrl(`${plain}?connection_limit=3`), `${plain}?connection_limit=3`);
});
