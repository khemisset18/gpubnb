import assert from 'node:assert/strict';
import {createHmac,randomBytes} from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import {PrismaClient} from '@prisma/client';
import {AgentosReadError} from '../src/agentos-read-engine.js';
const localDb=process.env.DATABASE_URL?new URL(process.env.DATABASE_URL):null;
const hasLocalTestDb=process.env.NODE_ENV!=='production'&&localDb?.hostname==='localhost'&&localDb.pathname==='/gpubnb';
process.env.NODE_ENV??='test';
process.env.DATABASE_URL??='postgresql://postgres:postgres@localhost:5432/gpubnb';
process.env.REDIS_URL??='redis://localhost:6379';
process.env.SESSION_SECRET??='test-session-secret-0123456789abcdef';
process.env.INTERNAL_SERVICE_TOKEN??='test-internal-token-0123456789abcdef';
process.env.PLATFORM_WALLET??='11111111111111111111111111111111';
const {config}=await import('../src/config.js');
const {registerAgentosRoutes}=await import('../src/agentos-routes.js');

test('approved endpoint API enforces workspace permissions, explicit consent and atomic per-account quota',{skip:!hasLocalTestDb},async t=>{
  const prior=config.AGENTOS_COLLABORATION_ENABLED,priorRegistry=config.AGENTOS_READ_ENDPOINTS_JSON;
  config.AGENTOS_COLLABORATION_ENABLED='true';
  config.AGENTOS_READ_ENDPOINTS_JSON=JSON.stringify([
    {id:'docs',label:'Docs',url:'https://docs.example.com/page',type:'document'},
    {id:'api',label:'API',url:'https://api.example.com/data',type:'json'},
  ]);
  const db=new PrismaClient(),app=Fastify();await app.register(cookie);
  const sessions=new Map<string,string>(),userIds:string[]=[];
  t.after(async()=>{config.AGENTOS_COLLABORATION_ENABLED=prior;config.AGENTOS_READ_ENDPOINTS_JSON=priorRegistry;await app.close();try{await db.user.deleteMany({where:{id:{in:userIds}}});}finally{await db.$disconnect();}});
  const calls:string[]=[];let fail=false;
  // A deterministic transport seam: no third-party network calls in CI.
  registerAgentosRoutes(app,db,{get:async(key:string)=>sessions.get(key)??null} as never,async endpoint=>{
    calls.push(endpoint.id);
    if(fail)throw new AgentosReadError('read_transport_failed');
    const text=endpoint.type==='document'?'<script>untrusted</script>':'{"ok":true}';
    return {contentType:endpoint.type==='document'?'text/html':'application/json',text,bytes:Buffer.byteLength(text)};
  });
  const human=async()=>{
    const name='read-'+randomBytes(8).toString('hex');
    const user=await db.user.create({data:{wallet:name,pseudonym:name}});userIds.push(user.id);
    const token=randomBytes(32).toString('base64url'),key=createHmac('sha256',config.SESSION_SECRET).update(token).digest('hex'),now=new Date().toISOString();
    sessions.set('session:'+key,JSON.stringify({userId:user.id,wallet:user.wallet,createdAt:now,lastSeenAt:now}));
    return {user,headers:{cookie:config.SESSION_COOKIE_NAME+'='+token}};
  };
  const alice=await human(),bob=await human();
  const inject=(method:'GET'|'POST'|'PUT',url:string,headers:Record<string,string>,payload?:object)=>app.inject({method,url,headers,...(payload?{payload}:{})});
  const enroll=async(h:typeof alice,name:string,allowedSpaces:string[])=>{
    const response=await inject('POST','/agentos/agents',h.headers,{name,description:'read fixture',authorizeCollaboration:true,allowedSpaces});
    assert.equal(response.statusCode,201,response.body);
    const {agent,token}=response.json();
    return {agent,headers:{authorization:'Bearer '+token}};
  };
  const first=await enroll(alice,'reader one',['browser']),second=await enroll(alice,'reader two',['tools']),denied=await enroll(alice,'denied',['missions']);
  const browser='/agentos/workspaces/browser/read-endpoints',tools='/agentos/workspaces/tools/read-endpoints',quota='/agentos/workspaces/budgets/read-quota';
  const docs=browser+'/docs/read',api=tools+'/api/read';
  assert.equal((await inject('GET',browser,{})).statusCode,401);
  assert.equal((await inject('GET',browser,denied.headers)).statusCode,403);
  assert.equal((await inject('GET',tools,first.headers)).statusCode,403);
  assert.equal((await inject('GET',quota,first.headers)).statusCode,403);
  const registry=await inject('GET',browser,first.headers);
  assert.equal(registry.statusCode,200,registry.body);
  assert.deepEqual(registry.json().endpoints.map((e:{id:string})=>e.id),['docs']);
  assert.equal(registry.headers['cache-control'],'no-store');
  assert.equal((await inject('POST',docs,first.headers,{authorizeRead:false})).statusCode,400);
  assert.equal((await inject('POST',docs,first.headers,{authorizeRead:true,url:'http://127.0.0.1/'})).statusCode,400);
  assert.equal((await inject('POST',browser+'/unknown/read',first.headers,{authorizeRead:true})).statusCode,404);
  assert.equal((await inject('POST',browser+'/api/read',first.headers,{authorizeRead:true})).statusCode,404);
  assert.equal((await inject('POST',api,first.headers,{authorizeRead:true})).statusCode,403);
  assert.equal(calls.length,0);
  const read=await inject('POST',docs,first.headers,{authorizeRead:true});
  assert.equal(read.statusCode,200,read.body);
  assert.equal(read.json().text,'<script>untrusted</script>');
  assert.equal(read.headers['cache-control'],'no-store');
  assert.equal((await inject('POST',api,second.headers,{authorizeRead:true})).statusCode,200);
  assert.equal((await inject('GET',quota,alice.headers)).json().used,2);
  assert.equal((await inject('GET',quota,bob.headers)).json().used,0);
  fail=true;
  assert.equal((await inject('POST',docs,alice.headers,{authorizeRead:true})).statusCode,502);
  assert.equal((await inject('GET',quota,alice.headers)).json().used,3);
  fail=false;
  await db.agentosReadQuota.update({where:{ownerId:alice.user.id},data:{count:29}});
  const race=await Promise.all([inject('POST',docs,first.headers,{authorizeRead:true}),inject('POST',api,second.headers,{authorizeRead:true})]);
  assert.deepEqual(race.map(r=>r.statusCode).sort(),[200,429]);
  assert.equal(calls.length,4);
  assert.equal((await inject('GET',quota,alice.headers)).json().remaining,0);
  assert.equal((await inject('POST',docs,alice.headers,{authorizeRead:true})).statusCode,429);
  assert.equal((await inject('POST',docs,bob.headers,{authorizeRead:true})).statusCode,200);
  await db.agentosReadQuota.update({where:{ownerId:alice.user.id},data:{day:'2000-01-01'}});
  assert.equal((await inject('GET',quota,alice.headers)).json().used,0);
  assert.equal((await inject('POST',docs,first.headers,{authorizeRead:true})).statusCode,200);
  assert.equal((await inject('GET',quota,alice.headers)).json().used,1);
  assert.equal((await inject('PUT','/agentos/agents/'+first.agent.id+'/permissions',alice.headers,{allowedSpaces:['missions']})).statusCode,200);
  assert.equal((await inject('POST',docs,first.headers,{authorizeRead:true})).statusCode,403);
  config.AGENTOS_COLLABORATION_ENABLED='false';
  assert.equal((await inject('POST',docs,alice.headers,{authorizeRead:true})).statusCode,503);
  assert.equal(calls.length,6);
});
