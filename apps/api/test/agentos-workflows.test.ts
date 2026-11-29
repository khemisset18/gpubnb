import assert from 'node:assert/strict';
import {createHmac,randomBytes} from 'node:crypto';
import test from 'node:test';
import Fastify from 'fastify';
import cookie from '@fastify/cookie';
import {PrismaClient} from '@prisma/client';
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

test('private multi-agent workflows enforce consent, ordering, exact principal and idempotent result submission',{skip:!hasLocalTestDb},async t=>{
  const prior=config.AGENTOS_COLLABORATION_ENABLED;config.AGENTOS_COLLABORATION_ENABLED='true';
  const db=new PrismaClient(),app=Fastify();await app.register(cookie);
  const sessions=new Map<string,string>(),userIds:string[]=[];
  t.after(async()=>{config.AGENTOS_COLLABORATION_ENABLED=prior;await app.close();try{await db.user.deleteMany({where:{id:{in:userIds}}});}finally{await db.$disconnect();}});
  registerAgentosRoutes(app,db,{get:async(key:string)=>sessions.get(key)??null} as never);
  const human=async()=>{
    const name='team-'+randomBytes(8).toString('hex');
    const user=await db.user.create({data:{wallet:name,pseudonym:name}});userIds.push(user.id);
    const token=randomBytes(32).toString('base64url'),key=createHmac('sha256',config.SESSION_SECRET).update(token).digest('hex'),now=new Date().toISOString();
    sessions.set('session:'+key,JSON.stringify({userId:user.id,wallet:user.wallet,createdAt:now,lastSeenAt:now}));
    return {user,headers:{cookie:config.SESSION_COOKIE_NAME+'='+token}};
  };
  const alice=await human(),bob=await human();
  const inject=(method:'GET'|'POST'|'PUT'|'DELETE',url:string,headers:Record<string,string>,payload?:object)=>app.inject({method,url,headers,...(payload?{payload}:{})});
  const enroll=async(h:typeof alice,name:string,allowedSpaces=['multiagent'])=>{
    const response=await inject('POST','/agentos/agents',h.headers,{name,description:'team fixture',authorizeCollaboration:true,allowedSpaces});
    assert.equal(response.statusCode,201,response.body);
    const {agent,token}=response.json();
    return {agent,headers:{authorization:'Bearer '+token}};
  };
  const first=await enroll(alice,'first'),second=await enroll(alice,'second'),unselected=await enroll(alice,'unselected'),outsider=await enroll(bob,'outsider'),denied=await enroll(alice,'denied',['missions']);
  const base='/agentos/workspaces/multiagent/workflows';
  const spec={title:'Review team',objective:'Shared objective',strategy:'SEQUENTIAL',steps:[{agentId:first.agent.id,instruction:'Private instruction A'},{agentId:second.agent.id,instruction:'Private instruction B'}],authorizeTeamSharing:true};
  assert.equal((await inject('GET',base,{})).statusCode,401);
  assert.equal((await inject('GET',base,denied.headers)).statusCode,403);
  assert.equal((await inject('POST',base,first.headers,spec)).statusCode,403);
  assert.equal((await inject('POST',base,alice.headers,{...spec,authorizeTeamSharing:false})).statusCode,400);
  assert.equal((await inject('POST',base,alice.headers,{...spec,steps:[spec.steps[0],spec.steps[0]]})).statusCode,400);
  assert.equal((await inject('POST',base,alice.headers,{...spec,steps:[spec.steps[0],{agentId:outsider.agent.id,instruction:'external'}]})).statusCode,404);
  assert.equal((await inject('POST',base,alice.headers,{...spec,steps:[spec.steps[0],{agentId:denied.agent.id,instruction:'denied'}]})).statusCode,404);
  const created=await inject('POST',base,alice.headers,spec);
  assert.equal(created.statusCode,201,created.body);
  const id=created.json().id,route=base+'/'+id;
  assert.equal(created.json().steps.length,2);
  assert.ok(created.json().steps.every((s:{status:string})=>s.status==='INVITED'));
  for(const who of [bob,unselected,outsider])assert.deepEqual((await inject('GET',base,who.headers)).json().workflows,[]);
  const invitation=await inject('GET',base,first.headers);
  assert.equal(invitation.json().workflows[0].steps.length,1);
  assert.ok(!invitation.body.includes('Private instruction A')&&!invitation.body.includes('Private instruction B'));
  assert.equal(invitation.headers['cache-control'],'no-store');
  assert.equal((await inject('POST',route+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,409);
  assert.equal((await inject('POST',route+'/consent',alice.headers,{accept:true})).statusCode,403);
  assert.equal((await inject('POST',route+'/consent',unselected.headers,{accept:true})).statusCode,404);
  assert.equal((await inject('POST',route+'/consent',first.headers,{accept:true,agentId:second.agent.id})).statusCode,400);
  assert.equal((await inject('POST',route+'/consent',first.headers,{accept:true})).statusCode,200);
  assert.equal((await inject('POST',route+'/consent',second.headers,{accept:false})).statusCode,200);
  assert.equal((await inject('POST',route+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,409);
  assert.equal((await inject('POST',route+'/consent',second.headers,{accept:true})).statusCode,200);
  const consented=await inject('GET',base,first.headers);
  assert.ok(consented.body.includes('Private instruction A')&&!consented.body.includes('Private instruction B'));
  assert.equal((await inject('POST',route+'/start',bob.headers,{authorizeTeamExecution:true})).statusCode,404);
  assert.equal((await inject('POST',route+'/start',first.headers,{authorizeTeamExecution:true})).statusCode,403);
  assert.equal((await inject('POST',route+'/start',alice.headers,{})).statusCode,400);
  assert.equal((await inject('POST',route+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,200);
  assert.equal((await inject('POST',route+'/claim',second.headers,{})).statusCode,409);
  assert.equal((await inject('POST',route+'/complete',first.headers,{output:'unclaimed'})).statusCode,409);
  assert.equal((await inject('POST',route+'/claim',alice.headers,{})).statusCode,403);
  assert.equal((await inject('POST',route+'/claim',outsider.headers,{})).statusCode,404);
  const claims=await Promise.all([inject('POST',route+'/claim',first.headers,{}),inject('POST',route+'/claim',first.headers,{})]);
  assert.ok(claims.every(x=>x.statusCode===200));
  assert.deepEqual(claims.map(x=>x.json().duplicate).sort(),[false,true]);
  assert.equal(claims[0].json().previousOutput,null);
  assert.equal(claims[0].json().instruction,'Private instruction A');
  const completions=await Promise.all([inject('POST',route+'/complete',first.headers,{output:'Result A'}),inject('POST',route+'/complete',first.headers,{output:'Result A'})]);
  assert.ok(completions.every(x=>x.statusCode===200));
  assert.deepEqual(completions.map(x=>x.json().duplicate).sort(),[false,true]);
  assert.equal((await inject('POST',route+'/complete',first.headers,{output:'changed'})).statusCode,409);
  assert.ok(!(await inject('GET',base,second.headers)).body.includes('Result A'));
  const next=await inject('POST',route+'/claim',second.headers,{});
  assert.equal(next.statusCode,200,next.body);assert.equal(next.json().previousOutput,'Result A');
  assert.equal(next.json().instruction,'Private instruction B');
  assert.equal((await inject('POST',route+'/complete',second.headers,{output:'x'.repeat(8001)})).statusCode,400);
  const completed=await inject('POST',route+'/complete',second.headers,{output:'Result B'});
  assert.equal(completed.json().status,'COMPLETED');
  assert.equal((await inject('GET',base,alice.headers)).json().workflows[0].steps[1].output,'Result B');
  assert.ok(!(await inject('GET',base,first.headers)).body.includes('Result B'));
  assert.equal((await inject('DELETE',route,bob.headers)).statusCode,404);
  assert.equal((await inject('DELETE',route,alice.headers)).statusCode,200);
  assert.deepEqual((await inject('GET',base,first.headers)).json().workflows,[]);

  await t.test('dependency graph releases only direct results and rejects expired attempts',async()=>{
    const independent=await enroll(alice,'independent');
    const graph={...spec,strategy:'DAG',stepTimeoutSeconds:30,steps:[
      {...spec.steps[0],dependsOn:[]},
      {...spec.steps[1],dependsOn:[]},
      {agentId:unselected.agent.id,instruction:'Compare the two reviews',dependsOn:[2,1]},
      {agentId:independent.agent.id,instruction:'Unrelated review',dependsOn:[]},
    ]};
    for(const dependsOn of [[1,1],[3],[4],[9],[-1]]){
      const steps=graph.steps.map((step,i)=>i===2?{...step,dependsOn}:step);
      assert.equal((await inject('POST',base,alice.headers,{...graph,steps})).statusCode,400);
    }
    assert.equal((await inject('POST',base,alice.headers,{...graph,stepTimeoutSeconds:29})).statusCode,400);
    assert.equal((await inject('POST',base,alice.headers,{...graph,strategy:'PARALLEL'})).statusCode,400);

    const dag=await inject('POST',base,alice.headers,graph);
    assert.equal(dag.statusCode,201,dag.body);
    const dagId=dag.json().id,dagRoute=base+'/'+dagId;
    assert.deepEqual(dag.json().steps[2].dependsOn,[1,2]);
    const invitation=(await inject('GET',base,unselected.headers)).json().workflows.find((row:{id:string})=>row.id===dagId);
    assert.equal(invitation.steps[0].dependsOn,undefined);
    assert.equal(invitation.steps[0].instruction,undefined);
    assert.equal((await inject('POST',dagRoute+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,409);
    assert.equal((await inject('POST',dagRoute+'/claim',outsider.headers,{})).statusCode,404);
    assert.equal((await inject('DELETE',dagRoute,alice.headers)).statusCode,404);
    for(const participant of [first,second,unselected,independent]){
      assert.equal((await inject('POST',dagRoute+'/consent',participant.headers,{accept:true})).statusCode,200);
    }
    const startedId=dagId, activeRoute=dagRoute;
    assert.equal((await inject('POST',activeRoute+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,200);
    assert.equal((await inject('POST',activeRoute+'/claim',unselected.headers,{})).statusCode,409);
    const roots=await Promise.all([first,second,independent].map(participant=>inject('POST',activeRoute+'/claim',participant.headers,{})));
    assert.ok(roots.every(root=>root.statusCode===200&&root.json().attempt===1&&root.json().dependencies.length===0));
    assert.equal((await inject('POST',activeRoute+'/complete',independent.headers,{attempt:1,output:'Unrelated result'})).statusCode,200);
    const duplicate=await inject('POST',activeRoute+'/claim',first.headers,{});
    assert.equal(duplicate.json().duplicate,true);
    assert.equal(duplicate.json().leaseExpiresAt,roots[0].json().leaseExpiresAt);
    const expire=async(position:number)=>{
      const now=Date.now();
      await db.agentosWorkflowStep.update({where:{workflowId_position:{workflowId:startedId,position}},
        data:{claimedAt:new Date(now-60_000),leaseExpiresAt:new Date(now-30_000)}});
    };
    await expire(1);
    assert.equal((await inject('POST',activeRoute+'/complete',first.headers,{attempt:1,output:'Late review'})).statusCode,409);
    const retried=await inject('POST',activeRoute+'/claim',first.headers,{});
    assert.equal(retried.json().attempt,2);
    assert.equal(retried.json().duplicate,false);
    assert.equal((await inject('POST',activeRoute+'/complete',first.headers,{output:'Missing attempt'})).statusCode,409);
    assert.equal((await inject('POST',activeRoute+'/complete',first.headers,{attempt:1,output:'Stale review'})).statusCode,409);
    const firstResult={attempt:2,output:'Review A'};
    assert.equal((await inject('POST',activeRoute+'/complete',first.headers,firstResult)).statusCode,200);
    assert.equal((await inject('POST',activeRoute+'/complete',first.headers,firstResult)).json().duplicate,true);
    assert.equal((await inject('POST',activeRoute+'/claim',unselected.headers,{})).statusCode,409);
    const failure={attempt:1,reason:'TEMPORARY_UNAVAILABLE'};
    assert.equal((await inject('POST',activeRoute+'/fail',second.headers,failure)).statusCode,200);
    assert.equal((await inject('POST',activeRoute+'/fail',second.headers,failure)).json().duplicate,true);
    assert.equal((await inject('POST',activeRoute+'/claim',second.headers,{})).json().attempt,2);
    assert.equal((await inject('POST',activeRoute+'/fail',second.headers,failure)).statusCode,409);
    assert.equal((await inject('POST',activeRoute+'/complete',second.headers,{attempt:2,output:'Review B'})).statusCode,200);
    assert.ok(!(await inject('GET',base,unselected.headers)).body.includes('Review A'));
    const joined=await inject('POST',activeRoute+'/claim',unselected.headers,{});
    assert.equal(joined.statusCode,200,joined.body);
    assert.deepEqual(joined.json().dependencies,[{position:1,output:'Review A'},{position:2,output:'Review B'}]);
    assert.equal((await inject('POST',activeRoute+'/fail',unselected.headers,failure)).statusCode,200);
    assert.equal((await inject('POST',activeRoute+'/claim',unselected.headers,{})).json().attempt,2);
    assert.equal((await inject('POST',activeRoute+'/fail',unselected.headers,{...failure,attempt:2})).statusCode,200);
    assert.equal((await inject('POST',activeRoute+'/claim',unselected.headers,{})).json().attempt,3);
    await expire(3);
    assert.equal((await inject('POST',activeRoute+'/claim',unselected.headers,{})).json().error,'workflow_attempts_exhausted');
    assert.equal((await inject('GET',base,alice.headers)).json().workflows.find((row:{id:string})=>row.id===startedId).status,'FAILED');
    assert.equal((await inject('POST',activeRoute+'/complete',unselected.headers,{attempt:3,output:'After expiry'})).statusCode,409);
    assert.equal((await inject('DELETE',activeRoute,alice.headers)).statusCode,200);
  });

  const parallel=await inject('POST',base,alice.headers,{...spec,strategy:'PARALLEL'});
  assert.equal(parallel.statusCode,201,parallel.body);const p=base+'/'+parallel.json().id;
  for(const agent of [first,second])assert.equal((await inject('POST',p+'/consent',agent.headers,{accept:true})).statusCode,200);
  const permission='/agentos/agents/'+second.agent.id+'/permissions';
  assert.equal((await inject('PUT',permission,alice.headers,{allowedSpaces:['missions']})).statusCode,200);
  assert.equal((await inject('POST',p+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,409);
  assert.equal((await inject('PUT',permission,alice.headers,{allowedSpaces:['multiagent']})).statusCode,200);
  assert.equal((await inject('POST',p+'/start',alice.headers,{authorizeTeamExecution:true})).statusCode,200);
  const parallelClaims=await Promise.all([inject('POST',p+'/claim',first.headers,{}),inject('POST',p+'/claim',second.headers,{})]);
  assert.ok(parallelClaims.every(x=>x.statusCode===200&&x.json().previousOutput===null));
  assert.equal((await inject('POST','/agentos/agents/'+second.agent.id+'/revoke',alice.headers,{})).statusCode,200);
  assert.equal((await inject('POST',p+'/complete',second.headers,{output:'revoked'})).statusCode,401);
  assert.equal((await inject('POST',p+'/cancel',alice.headers,{})).statusCode,200);
  assert.equal((await inject('POST',p+'/complete',first.headers,{output:'late'})).statusCode,409);
  assert.equal((await inject('DELETE',p,alice.headers)).statusCode,200);
});
