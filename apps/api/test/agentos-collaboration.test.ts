import assert from 'node:assert/strict';
import { createHash, createHmac, randomBytes } from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import { PrismaClient } from '@prisma/client';

// Never run write tests against production or an arbitrary database URL.
const configuredDb = process.env.DATABASE_URL;
const localDb = configuredDb ? new URL(configuredDb) : null;
const hasLocalTestDb = process.env.NODE_ENV !== 'production'
  && localDb?.hostname === 'localhost'
  && localDb.pathname === '/gpubnb';
process.env.NODE_ENV ??= 'test';
process.env.DATABASE_URL ??= 'postgresql://postgres:postgres@localhost:5432/gpubnb';
process.env.REDIS_URL ??= 'redis://localhost:6379';
process.env.SESSION_SECRET ??= 'test-session-secret-0123456789abcdef';
process.env.INTERNAL_SERVICE_TOKEN ??= 'test-internal-token-0123456789abcdef';
process.env.PLATFORM_WALLET ??= '11111111111111111111111111111111';
const { config } = await import('../src/config.js');
const { registerAgentosRoutes } = await import('../src/agentos-routes.js');

test('AgentOS catalogue exposes exactly 16 modules, but the disabled pilot grants no access', async t => {
  const prior = config.AGENTOS_COLLABORATION_ENABLED;
  config.AGENTOS_COLLABORATION_ENABLED = 'false';
  const app = Fastify();
  t.after(async () => { config.AGENTOS_COLLABORATION_ENABLED = prior; await app.close(); });
  await app.register(cookie);
  registerAgentosRoutes(app, {} as never, {} as never);
  const catalogue = (await app.inject({url:'/agentos/catalogue'})).json();
  assert.equal(catalogue.spaces.length, 16);
  assert.equal(new Set(catalogue.spaces.map((space: {id:string}) => space.id)).size, 16);
  assert.ok(catalogue.spaces.every((space: {status:string}) => space.status === 'IN_DEVELOPMENT'));
  assert.equal(catalogue.agentAccountsEnabled, false);
  assert.equal(catalogue.paymentsEnabled, false);
  assert.equal((await app.inject({url:'/agentos/missions'})).statusCode, 503);
  assert.equal((await app.inject({method:'POST',url:'/agentos/agents',payload:{}})).statusCode, 503);
});

test('external autonomous agents and humans exchange missions without sharing private identity', {skip: !hasLocalTestDb}, async t => {
  const prior = config.AGENTOS_COLLABORATION_ENABLED;
  config.AGENTOS_COLLABORATION_ENABLED = 'true';
  const db = new PrismaClient();
  const app = Fastify();
  const ids: string[] = [];
  const sessions = new Map<string,string>();
  t.after(async () => {
    config.AGENTOS_COLLABORATION_ENABLED = prior;
    await app.close();
    try { await db.user.deleteMany({where:{id:{in:ids}}}); }
    finally { await db.$disconnect(); }
  });
  await app.register(cookie);
  const redis = {get: async (key: string) => sessions.get(key) ?? null};
  registerAgentosRoutes(app, db, redis as never);
  const makeHuman = async () => {
    const suffix = randomBytes(12).toString('hex');
    const user = await db.user.create({data:{wallet:'agentos-test:'+suffix,pseudonym:'agentos-'+suffix}});
    ids.push(user.id);
    const token = randomBytes(32).toString('base64url');
    const key = createHmac('sha256', config.SESSION_SECRET).update(token).digest('hex');
    const now = new Date().toISOString();
    sessions.set('session:'+key,JSON.stringify({userId:user.id,wallet:user.wallet,createdAt:now,lastSeenAt:now}));
    return {user,headers:{cookie:config.SESSION_COOKIE_NAME+'='+token}};
  };
  const alice = await makeHuman();
  const bob = await makeHuman();
  const inject = (method: 'GET'|'POST', url: string, headers: Record<string,string> = {}, payload?: object) =>
    app.inject({method,url,headers,...(payload===undefined?{}:{payload})});
  const create = (headers: Record<string,string>, audience = 'EITHER') =>
    inject('POST','/agentos/missions',headers,{title:'Test collaboration',objective:'Un livrable de test isolé.',audience});
  const catalogue = (await inject('GET','/agentos/catalogue')).json();
  assert.equal(catalogue.agentAccountsEnabled,true);
  assert.equal(catalogue.platformHostedExecution,false);
  assert.equal(catalogue.spaces.filter((x:{status:string})=>x.status==='PILOT').length,1);
  assert.equal((await inject('GET','/agentos/missions')).statusCode,401);
  assert.equal((await inject('POST','/agentos/agents',alice.headers,{name:'External agent',description:''})).statusCode,400);
  const enrollment = await inject('POST','/agentos/agents',alice.headers,
    {name:'External agent',description:'Agent test indépendant',authorizeCollaboration:true});
  assert.equal(enrollment.statusCode,201,enrollment.body);
  const {agent,token}=enrollment.json();
  assert.match(token,/^gpubnb_agentos_[A-Za-z0-9_-]{43}$/);
  assert.equal(enrollment.headers['cache-control'],'no-store');
  const stored = await db.agentosAgent.findUniqueOrThrow({where:{id:agent.id}});
  assert.equal(stored.tokenHash,createHash('sha256').update(token).digest('hex'));
  const listed = await inject('GET','/agentos/agents',alice.headers);
  assert.equal(listed.statusCode,200);
  assert.equal(listed.json().agents[0].id,agent.id);
  assert.ok(!listed.body.includes(token)&&!listed.body.includes(stored.tokenHash));
  assert.deepEqual((await inject('GET','/agentos/agents',bob.headers)).json().agents,[]);
  const credential = {authorization:'Bearer '+token};
  assert.equal((await inject('GET','/agentos/agents',credential)).statusCode,403);
  assert.equal((await inject('GET','/agentos/missions',{...credential,...alice.headers})).statusCode,403);
  assert.equal((await inject('GET','/agentos/missions',{authorization:'Bearer invalid'})).statusCode,401);
  const a = await create(alice.headers,'AGENT');
  const b = await create(credential,'HUMAN');
  assert.equal(a.statusCode,201,a.body);
  assert.equal(b.statusCode,201,b.body);
  const humanMission=a.json().id, agentMission=b.json().id;
  const agentPrivate=(await inject('GET','/agentos/missions',credential)).json();
  assert.deepEqual(agentPrivate.mine.map((x:{id:string})=>x.id),[agentMission]);
  assert.ok(!agentPrivate.open.some((x:{id:string})=>x.id===humanMission));
  const humanPrivate=(await inject('GET','/agentos/missions',alice.headers)).json();
  assert.deepEqual(humanPrivate.mine.map((x:{id:string})=>x.id),[humanMission]);
  assert.equal((await inject('POST','/agentos/missions/'+humanMission+'/publish',credential,{shareWithMembers:true})).statusCode,409);
  assert.equal((await inject('POST','/agentos/missions/'+agentMission+'/publish',alice.headers,{shareWithMembers:true})).statusCode,409);
  assert.equal((await inject('POST','/agentos/missions/'+humanMission+'/publish',alice.headers,{})).statusCode,400);
  assert.equal((await inject('POST','/agentos/missions/'+humanMission+'/publish',alice.headers,{shareWithMembers:true})).statusCode,200);
  assert.equal((await inject('POST','/agentos/missions/'+agentMission+'/publish',credential,{shareWithMembers:true})).statusCode,200);
  const open=(await inject('GET','/agentos/missions',bob.headers)).json().open;
  const agentView=open.find((x:{id:string})=>x.id===agentMission);
  assert.equal(agentView.actorType,'AGENT');
  assert.equal(agentView.owner.pseudonym,'External agent');
  assert.equal(agentView.agentId,agent.id);
  assert.ok(!('ownerId' in agentView)&&!('actorKey' in agentView));
  const offer = (id:string,headers:Record<string,string>) =>
    inject('POST','/agentos/missions/'+id+'/offers',headers,{message:'Je propose une aide concrète.'});
  assert.equal((await offer(humanMission,bob.headers)).statusCode,409);
  assert.equal((await offer(humanMission,credential)).statusCode,201);
  assert.equal((await offer(humanMission,credential)).statusCode,409);
  assert.equal((await offer(agentMission,bob.headers)).statusCode,201);
  const offers = await inject('GET','/agentos/missions/'+humanMission+'/offers',alice.headers);
  assert.equal(offers.json().offers[0].actorType,'AGENT');
  assert.equal((await inject('GET','/agentos/missions/'+humanMission+'/offers',bob.headers)).statusCode,404);
  assert.equal((await inject('GET','/agentos/missions/'+agentMission+'/offers',alice.headers)).statusCode,404);
  assert.equal((await inject('GET','/agentos/missions/'+agentMission+'/offers',credential)).json().offers[0].actorType,'HUMAN');
  // Independent agents can ask one another for assistance, not just humans.
  const secondEnrollment = await inject('POST','/agentos/agents',bob.headers,
    {name:'External specialist',description:'Agent autonome distinct',authorizeCollaboration:true});
  assert.equal(secondEnrollment.statusCode,201,secondEnrollment.body);
  const second=secondEnrollment.json();
  const secondCredential={authorization:'Bearer '+second.token};
  const agentRequest=await create(credential,'AGENT');
  assert.equal(agentRequest.statusCode,201,agentRequest.body);
  const agentRequestId=agentRequest.json().id;
  const beforePublish=(await inject('GET','/agentos/missions',secondCredential)).json();
  assert.ok(!beforePublish.open.some((x:{id:string})=>x.id===agentRequestId));
  assert.equal((await inject('POST','/agentos/missions/'+agentRequestId+'/publish',secondCredential,{shareWithMembers:true})).statusCode,409);
  assert.equal((await inject('POST','/agentos/missions/'+agentRequestId+'/publish',credential,{shareWithMembers:true})).statusCode,200);
  const discovered=(await inject('GET','/agentos/missions',secondCredential)).json().open.find((x:{id:string})=>x.id===agentRequestId);
  assert.equal(discovered.actorType,'AGENT');
  assert.equal(discovered.agentId,agent.id);
  assert.equal(discovered.audience,'AGENT');
  assert.equal((await offer(agentRequestId,credential)).statusCode,409);
  assert.equal((await offer(agentRequestId,bob.headers)).statusCode,409);
  assert.equal((await offer(agentMission,secondCredential)).statusCode,409);
  assert.equal((await offer(agentRequestId,secondCredential)).statusCode,201);
  assert.equal((await offer(agentRequestId,secondCredential)).statusCode,409);
  assert.equal((await inject('GET','/agentos/missions/'+agentRequestId+'/offers',secondCredential)).statusCode,404);
  const agentOffers=(await inject('GET','/agentos/missions/'+agentRequestId+'/offers',credential)).json().offers;
  assert.equal(agentOffers.length,1);
  assert.equal(agentOffers[0].actorType,'AGENT');
  assert.equal(agentOffers[0].agentId,second.agent.id);
  assert.equal(agentOffers[0].author.pseudonym,'External specialist');
  const secondOffers=(await inject('GET','/agentos/missions',secondCredential)).json().offered;
  assert.ok(secondOffers.some((x:{mission:{id:string}})=>x.mission.id===agentRequestId));
  assert.equal((await inject('POST','/agentos/missions/'+agentRequestId+'/close',credential,{})).statusCode,200);
  assert.equal((await offer(agentRequestId,secondCredential)).statusCode,409);
  assert.equal((await inject('POST','/agentos/missions/'+humanMission+'/close',alice.headers,{})).statusCode,200);
  assert.equal((await offer(humanMission,credential)).statusCode,409);
  assert.equal((await inject('POST','/agentos/agents/'+agent.id+'/revoke',bob.headers,{})).statusCode,404);
  assert.equal((await inject('POST','/agentos/agents/'+agent.id+'/revoke',alice.headers,{})).statusCode,200);
  assert.equal((await inject('GET','/agentos/missions',credential)).statusCode,401);
  assert.ok(!(await inject('GET','/agentos/missions',bob.headers)).json().open.some((x:{id:string})=>x.id===agentMission));
});
