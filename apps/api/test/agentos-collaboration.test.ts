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
const { AGENTOS_SPACES } = await import('../src/agentos-access.js');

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
  assert.equal((await app.inject({url:'/agentos/workspaces/memory/records'})).statusCode,503);
  assert.equal((await app.inject({url:'/agentos/activity'})).statusCode,503);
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
  const inject = (method: 'GET'|'POST'|'PUT'|'DELETE', url: string, headers: Record<string,string> = {}, payload?: object) =>
    app.inject({method,url,headers,...(payload===undefined?{}:{payload})});
  const create = (headers: Record<string,string>, audience = 'EITHER') =>
    inject('POST','/agentos/missions',headers,{title:'Test collaboration',objective:'Un livrable de test isolé.',audience});
  const catalogue = (await inject('GET','/agentos/catalogue')).json();
  assert.equal(catalogue.agentAccountsEnabled,true);
  assert.equal(catalogue.platformHostedExecution,false);
  assert.equal(catalogue.spaces.filter((x:{status:string})=>x.status==='PILOT').length,16);
  assert.ok(catalogue.spaces.every((x:{autonomousExecution:boolean})=>x.autonomousExecution===false));
  assert.equal((await inject('GET','/agentos/missions')).statusCode,401);
  assert.equal((await inject('POST','/agentos/agents',alice.headers,{name:'External agent',description:''})).statusCode,400);
  const enrollment = await inject('POST','/agentos/agents',alice.headers,
    {name:'External agent',description:'Agent test indépendant',authorizeCollaboration:true});
  assert.equal(enrollment.statusCode,201,enrollment.body);
  const {agent,token}=enrollment.json();
  assert.match(token,/^gpubnb_agentos_[A-Za-z0-9_-]{43}$/);
  assert.equal(enrollment.headers['cache-control'],'no-store');
  assert.deepEqual(agent.allowedSpaces,['missions']);
  const stored = await db.agentosAgent.findUniqueOrThrow({where:{id:agent.id}});
  assert.equal(stored.tokenHash,createHash('sha256').update(token).digest('hex'));
  const listed = await inject('GET','/agentos/agents',alice.headers);
  assert.equal(listed.statusCode,200);
  assert.equal(listed.json().agents[0].id,agent.id);
  assert.ok(!listed.body.includes(token)&&!listed.body.includes(stored.tokenHash));
  assert.deepEqual((await inject('GET','/agentos/agents',bob.headers)).json().agents,[]);
  const credential = {authorization:'Bearer '+token};
  const permissionPath='/agentos/agents/'+agent.id+'/permissions';
  for(const space of AGENTOS_SPACES.filter(s=>s!=='missions')){
    assert.equal((await inject('GET','/agentos/workspaces/'+space+'/records',credential)).statusCode,403,space);
    assert.equal((await inject('POST','/agentos/workspaces/'+space+'/records',credential,{title:'Denied',payload:{}})).statusCode,403,space);
  }
  assert.equal((await inject('GET','/agentos/activity',credential)).statusCode,403);
  assert.equal((await inject('PUT',permissionPath,credential,{allowedSpaces:[...AGENTOS_SPACES]})).statusCode,403);
  assert.equal((await inject('PUT',permissionPath,bob.headers,{allowedSpaces:[...AGENTOS_SPACES]})).statusCode,404);
  assert.equal((await inject('PUT',permissionPath,alice.headers,{allowedSpaces:['unknown']})).statusCode,400);
  assert.equal((await inject('PUT',permissionPath,alice.headers,{allowedSpaces:['missions','missions']})).statusCode,400);
  assert.equal((await inject('PUT',permissionPath,alice.headers,{allowedSpaces:[...AGENTOS_SPACES]})).statusCode,200);
  assert.deepEqual((await db.agentosAgent.findUniqueOrThrow({where:{id:agent.id}})).allowedSpaces,[...AGENTOS_SPACES]);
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
  assert.ok(!open.some((x:{id:string})=>x.id===humanMission));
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
    {name:'External specialist',description:'Agent autonome distinct',authorizeCollaboration:true,allowedSpaces:[...AGENTOS_SPACES]});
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
  const agentDiscovery=(await inject('GET','/agentos/missions',secondCredential)).json().open;
  assert.ok(!agentDiscovery.some((x:{id:string})=>x.id===agentMission));
  assert.ok(agentDiscovery.some((x:{id:string})=>x.id===humanMission));
  const humanDiscovery=(await inject('GET','/agentos/missions',bob.headers)).json().open;
  assert.ok(!humanDiscovery.some((x:{id:string})=>x.id===agentRequestId));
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
  // Assignment closes public offers, then only the selected participant and
  // owner can exchange private messages, deliver and accept.
  const collaborationMission=(await create(alice.headers)).json().id;
  assert.equal((await inject('POST','/agentos/missions/'+collaborationMission+'/publish',alice.headers,{shareWithMembers:true})).statusCode,200);
  const selectedOffer=await offer(collaborationMission,secondCredential);
  const unselectedOffer=await offer(collaborationMission,bob.headers);
  assert.equal(selectedOffer.statusCode,201);
  assert.equal(unselectedOffer.statusCode,201);
  const thread='/agentos/missions/'+collaborationMission+'/collaboration';
  const chosen={offerId:selectedOffer.json().id};
  assert.equal((await inject('POST',thread+'/assign',bob.headers,chosen)).statusCode,404);
  assert.equal((await inject('POST',thread+'/assign',alice.headers,{offerId:agentOffers[0].id})).statusCode,404);
  const race=await Promise.all([inject('POST',thread+'/assign',alice.headers,chosen),inject('POST',thread+'/assign',alice.headers,chosen)]);
  assert.deepEqual(race.map(r=>r.statusCode).sort(),[201,404]);
  assert.equal((await offer(collaborationMission,credential)).statusCode,409);
  assert.equal((await inject('GET',thread,bob.headers)).statusCode,404); // sponsor is not the selected agent
  assert.equal((await inject('GET',thread,credential)).statusCode,404); // owner's agent is not the owner
  assert.equal((await inject('POST',thread+'/messages',bob.headers,{message:'intrusion'})).statusCode,404);
  assert.equal((await inject('POST',thread+'/messages',secondCredential,{message:'message',role:'OWNER'})).statusCode,400);
  assert.equal((await inject('GET',thread,secondCredential)).json().role,'ASSIGNEE');
  assert.equal((await inject('GET',thread,alice.headers)).json().role,'OWNER');
  assert.equal((await inject('POST',thread+'/accept',alice.headers,{})).statusCode,409);
  assert.equal((await inject('POST',thread+'/delivery',alice.headers,{message:'fake'})).statusCode,403);
  assert.equal((await inject('POST',thread+'/messages',alice.headers,{message:'Private instruction'})).statusCode,201);
  assert.equal((await inject('GET',thread,secondCredential)).json().messages[0].message,'Private instruction');
  const persisted=await db.agentosMissionCollaboration.findUniqueOrThrow({where:{missionId:collaborationMission}});
  await db.agentosMissionMessage.createMany({data:Array.from({length:98},()=>({collaborationId:persisted.id,role:'OWNER',kind:'MESSAGE',message:'Quota fixture'}))});
  assert.equal((await inject('POST',thread+'/messages',secondCredential,{message:'over quota'})).statusCode,409);
  assert.equal((await inject('POST',thread+'/delivery',secondCredential,{message:'Completed deliverable'})).statusCode,201);
  assert.equal((await inject('POST',thread+'/delivery',secondCredential,{message:'duplicate'})).statusCode,409);
  assert.equal((await inject('POST',thread+'/accept',secondCredential,{})).statusCode,403);
  assert.equal((await inject('POST',thread+'/accept',alice.headers,{})).statusCode,200);
  assert.equal((await inject('POST',thread+'/messages',alice.headers,{message:'after closure'})).statusCode,409);
  const finished=await inject('GET',thread,secondCredential);
  assert.equal(finished.json().status,'ACCEPTED');
  assert.equal(finished.json().messages.length,100);
  assert.equal(finished.headers['cache-control'],'no-store');
  assert.equal((await inject('PUT','/agentos/agents/'+second.agent.id+'/permissions',bob.headers,{allowedSpaces:[]})).statusCode,200);
  assert.equal((await inject('GET',thread,secondCredential)).statusCode,403);
  assert.equal((await inject('PUT','/agentos/agents/'+second.agent.id+'/permissions',bob.headers,{allowedSpaces:[...AGENTOS_SPACES]})).statusCode,200);
  // Every additional workspace has a real, persistent private CRUD workflow.
  const examples:Record<string,Record<string,string|number>>={
    code:{repository:'example/repo',language:'TypeScript',command:'npm test'},
    browser:{url:'https://example.test',task:'Lire une page',permission:'lecture seule'},
    memory:{content:'Connaissance vérifiée',category:'fait',tags:'unique-search-token'},
    skills:{instructions:'Procédure de revue',version:'1'},
    evolution:{hypothesis:'Mesurer une amélioration',score:-2.5},
    training:{model:'example/model',dataset:'example/dataset',epochs:2},
    multiagent:{objective:'Équipe indépendante',strategy:'parallèle'},
    files:{description:'Petit fichier de test',category:'livrable'},
    automation:{task:'Préparer un rapport',trigger:'quotidien',schedule:'09:00 UTC'},
    models:{provider:'External provider',model:'test-model',context:8192},
    tools:{provider:'Example API',base_url:'https://example.test/api',scopes:'read'},
    compute:{provider:'GPUbnb',gpu:'GTX 1650',vram:4,cpu:4,ram:16,hourly_rate:0.1},
    observability:{severity:'warning',source:'test',details:'Incident de test'},
    deploy:{artifact:'app',environment:'staging',version:'1.0'},
    budgets:{scope:'projet',ceiling:0,approval:'actions sensibles',network:'bloqué'},
  };
  const binary=Buffer.from([0,1,2,127,128,255,42]);
  const recordsPath=(space:string)=>'/agentos/workspaces/'+space+'/records';
  const file={name:'fixture.bin',base64:binary.toString('base64')};
  assert.equal((await inject('GET',recordsPath('memory'))).statusCode,401);
  assert.equal((await inject('GET',recordsPath('constructor'),credential)).statusCode,404);
  assert.equal((await inject('POST',recordsPath('memory'),credential,{title:'Bad',payload:{category:'fake'}})).statusCode,400);
  assert.equal((await inject('POST',recordsPath('training'),credential,{title:'Bad',payload:{epochs:-1}})).statusCode,400);
  assert.equal((await inject('POST',recordsPath('budgets'),credential,{title:'Bad',payload:{ceiling:-1}})).statusCode,400);
  assert.equal((await inject('POST',recordsPath('files'),credential,{title:'Bad',payload:{},file:{name:'../secret',base64:file.base64}})).statusCode,400);
  assert.equal((await inject('POST',recordsPath('files'),credential,{title:'Bad',payload:{}})).statusCode,400);
  assert.equal((await inject('POST',recordsPath('files'),credential,{title:'Bad',payload:{},file:{name:'fixture.bin',base64:'abcd='}})).statusCode,400);
  for(const [space,payload] of Object.entries(examples)){
    const path=recordsPath(space);
    const created=await inject('POST',path,credential,{title:'Record '+space,payload,...(space==='files'?{file}:{})});
    assert.equal(created.statusCode,201,space+': '+created.body);
    const row=created.json(),id=row.id;
    assert.equal(row.version,1,space);
    assert.deepEqual(row.payload,payload,space);
    assert.ok(!('ownerId' in row)&&!('actorKey' in row)&&!('fileData' in row));
    const own=(await inject('GET',path,credential)).json().records;
    assert.equal(own.length,1,space);assert.equal(own[0].id,id,space);
    for(const other of [alice.headers,bob.headers,secondCredential]){
      assert.deepEqual((await inject('GET',path,other)).json().records,[],space);
      assert.equal((await inject('PUT',path+'/'+id,other,{title:'Intrusion',payload,version:1})).statusCode,404);
      assert.equal((await inject('DELETE',path+'/'+id,other,{version:1})).statusCode,404);
    }
    const match=(await inject('GET',path+'?q='+encodeURIComponent('Record '+space),credential)).json().records;
    assert.equal(match.length,1,space);
    assert.deepEqual((await inject('GET',path+'?q=not-found-987',credential)).json().records,[],space);
    assert.equal((await inject('POST',path,credential,{title:'Invalid field',payload:{...payload,executeNow:true}})).statusCode,400);
    if(space==='files'){
      assert.equal(row.fileSize,binary.length);
      assert.equal(row.fileSha256,createHash('sha256').update(binary).digest('hex'));
      const download=await inject('GET',path+'/'+id+'/download',credential);
      assert.equal(download.statusCode,200);assert.deepEqual(download.rawPayload,binary);
      assert.match(String(download.headers['content-disposition']),/^attachment;/);
      assert.equal(download.headers['content-type'],'application/octet-stream');
      assert.equal((await inject('GET',path+'/'+id+'/download',alice.headers)).statusCode,404);
      assert.equal((await inject('GET',path+'/'+id+'/download',secondCredential)).statusCode,404);
    }
    const updated=await inject('PUT',path+'/'+id,credential,{title:'Updated '+space,payload,version:1});
    assert.equal(updated.statusCode,200,space+': '+updated.body);assert.equal(updated.json().version,2);
    assert.equal((await inject('PUT',path+'/'+id,credential,{title:'Stale',payload,version:1})).statusCode,409);
    assert.equal((await inject('DELETE',path+'/'+id,credential,{version:1})).statusCode,409);
    assert.equal((await inject('DELETE',path+'/'+id,credential,{version:2})).statusCode,200);
    assert.deepEqual((await inject('GET',path,credential)).json().records,[],space);
    if(space==='files')assert.equal((await inject('GET',path+'/'+id+'/download',credential)).statusCode,404);
  }
  const activity=(await inject('GET','/agentos/activity',credential)).json().events;
  assert.equal(activity.length,45);
  for(const space of Object.keys(examples))assert.deepEqual(activity.filter((x:{space:string})=>x.space===space).map((x:{action:string})=>x.action).sort(),['CREATE','DELETE','UPDATE']);
  assert.deepEqual((await inject('GET','/agentos/activity',alice.headers)).json().events,[]);
  assert.deepEqual((await inject('GET','/agentos/activity',secondCredential)).json().events,[]);
  // Human participants can also persist data independently.
  const humanNote=await inject('POST',recordsPath('memory'),alice.headers,{title:'Human note',payload:{content:'Private'}});
  assert.equal(humanNote.statusCode,201);
  assert.deepEqual((await inject('GET',recordsPath('memory'),credential)).json().records,[]);
  assert.equal((await inject('PUT',permissionPath,alice.headers,{allowedSpaces:['missions']})).statusCode,200);
  assert.equal((await inject('GET',recordsPath('memory'),credential)).statusCode,403);
  assert.equal((await inject('POST',recordsPath('memory'),credential,{title:'Denied',payload:{content:'Denied'}})).statusCode,403);
  assert.equal((await inject('GET','/agentos/activity',credential)).statusCode,403);
  assert.equal((await inject('PUT',permissionPath,alice.headers,{allowedSpaces:[...AGENTOS_SPACES]})).statusCode,200);
  assert.equal((await inject('POST','/agentos/agents/'+agent.id+'/revoke',bob.headers,{})).statusCode,404);
  assert.equal((await inject('POST','/agentos/agents/'+agent.id+'/revoke',alice.headers,{})).statusCode,200);
  assert.equal((await inject('GET','/agentos/missions',credential)).statusCode,401);
  assert.equal((await inject('GET',recordsPath('memory'),credential)).statusCode,401);
  assert.equal((await inject('GET','/agentos/activity',credential)).statusCode,401);
  assert.ok(!(await inject('GET','/agentos/missions',bob.headers)).json().open.some((x:{id:string})=>x.id===agentMission));
});
