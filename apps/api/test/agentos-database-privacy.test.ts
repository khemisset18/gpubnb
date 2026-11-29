import assert from 'node:assert/strict';
import { randomBytes } from 'node:crypto';
import test from 'node:test';
import { PrismaClient } from '@prisma/client';

const localDb = process.env.DATABASE_URL ? new URL(process.env.DATABASE_URL) : null;
const hasLocalDb = process.env.NODE_ENV !== 'production'
  && localDb?.hostname === 'localhost' && localDb.pathname === '/gpubnb';

test('all AgentOS tables have a database boundary for browser roles', { skip: !hasLocalDb }, async t => {
  const db = new PrismaClient();
  t.after(() => db.$disconnect());
  const tables = await db.$queryRaw<Array<{ name: string; rls: boolean; browserGrant: boolean }>>`
    SELECT c.relname::TEXT AS name, c.relrowsecurity AS rls,
      EXISTS (
        SELECT 1
        FROM aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) a
        LEFT JOIN pg_roles r ON r.oid = a.grantee
        WHERE a.grantee = 0 OR r.rolname IN ('anon', 'authenticated')
      ) AS "browserGrant"
    FROM pg_class c
    JOIN pg_namespace n ON c.relnamespace = n.oid
    WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relname LIKE 'Agentos%'
    ORDER BY c.relname
  `;
  assert.ok(tables.length >= 19);
  assert.deepEqual(tables.filter(table => !table.rls || table.browserGrant), []);

  const rollback = new Error('Roll back the test role and rows');
  await assert.rejects(db.$transaction(async tx => {
    const name = 'agentos-db-privacy-' + randomBytes(8).toString('hex');
    const user = await tx.user.create({ data: { wallet: name, pseudonym: name } });
    const workflow = await tx.agentosWorkflow.create({ data: {
      ownerId: user.id, title: 'Private workflow', objective: 'Database isolation fixture', strategy: 'PARALLEL',
    } });
    await tx.$executeRaw`CREATE ROLE agentos_rls_fixture NOLOGIN`;
    await tx.$executeRaw`GRANT USAGE ON SCHEMA public TO agentos_rls_fixture`;
    await tx.$executeRaw`GRANT SELECT ON TABLE "AgentosWorkflow" TO agentos_rls_fixture`;
    await tx.$executeRaw`SET LOCAL ROLE agentos_rls_fixture`;
    const exposed = await tx.$queryRaw`SELECT "id" FROM "AgentosWorkflow" WHERE "id" = ${workflow.id}`;
    assert.deepEqual(exposed, []);
    throw rollback;
  }), error => error === rollback);
});
