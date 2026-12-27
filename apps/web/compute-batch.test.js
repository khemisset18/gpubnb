import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const code = readFileSync(new URL('./compute-batch.js',import.meta.url),'utf8');

function makeNode(){
  return {disabled:true,children:[],textContent:'',value:'',handlers:{},
    append(...items){this.children.push(...items);},
    replaceChildren(...items){this.children=items;},
    addEventListener(event,fn){this.handlers[event]=fn;}
  };
}
async function harness({jobs=[],status='RUNNING'}={}){
  const nodes=Object.fromEntries(['computeNotice','computeRun','computeStop','computeActivate','computeJobs','computeForm','computeA','computeB','computeTitle','computeReady','computeWork','computeResults','computeEnd'].map(id=>[id,makeNode()]));
  const calls=[];
  const data={session:{status,expiresAt:new Date(Date.now()+300_000).toISOString()},jobs};
  runInNewContext(code,{
    URLSearchParams, location:{search:'?id=session'},window:{GPUBNB_API_URL:'https://staging.invalid'},
    document:{querySelector:s=>nodes[s.slice(1)],createElement:makeNode}, confirm:()=>true,
    setInterval:()=>1,clearInterval:()=>{}, fetch:async(path,opts)=>{
      calls.push({path,opts});
      return {ok:true,json:async()=>data};
    }
  });
  await new Promise(resolve=>setImmediate(resolve));
  return {nodes,calls};
}

test('Compute form submits authorized vectors to the session route and no financial endpoint',async()=>{
  const {nodes,calls}=await harness();
  nodes.computeA.value='1,-2';
  nodes.computeB.value='3,4';
  await nodes.computeForm.handlers.submit({preventDefault(){}});
  const actions=calls.filter(c=>c.opts.method==='POST');
  assert.equal(actions.length,1);
  assert.match(actions[0].path,/\/workspace-sessions\/session\/compute-batches$/);
  assert.deepEqual(JSON.parse(actions[0].opts.body),{operation:'vector-add-i32',a:[1,-2],b:[3,4]});
});
test('unfinished jobs disable duplicate submission and unclean results are not rendered',async()=>{
  const {nodes}=await harness({jobs:[
    {status:'RUNNING'},
    {status:'COMPLETED',result:{metrics:{valuesJson:'<script>must not be shown</script>',containerCleaned:false,gpuQuiescent:true}}},
  ]});
  assert.equal(nodes.computeRun.disabled,true);
  assert.equal(nodes.computeJobs.children[1].children.length,1);
});
test('a session being stopped can neither submit nor stop a second time',async()=>{
  const {nodes}=await harness({status:'STOP_REQUESTED'});
  assert.equal(nodes.computeRun.disabled,true);
  assert.equal(nodes.computeStop.disabled,true);
});

test('opening a ready Compute session calls only its distinct activation endpoint',async()=>{
  const ready=await harness({status:'READY'});
  assert.equal(ready.nodes.computeRun.disabled,true);
  assert.equal(ready.nodes.computeActivate.disabled,false);
  await ready.nodes.computeActivate.handlers.click();
  const posts=ready.calls.filter(c=>c.opts.method==='POST');
  assert.equal(posts.length,1);
  assert.match(posts[0].path,/\/workspace-sessions\/session\/compute-activate$/);
});

test('each state shows one clear title and only its own controls',async()=>{
  const shown=async status=>{
    const {nodes}=await harness({status});
    return [nodes.computeTitle.textContent,...['computeReady','computeWork','computeEnd'].filter(id=>!nodes[id].hidden)];
  };
  assert.deepEqual(await shown('PREPARING'),['Votre espace se prépare','computeEnd']);
  assert.deepEqual(await shown('READY'),['Votre espace est prêt','computeReady','computeEnd']);
  assert.deepEqual(await shown('RUNNING'),['Votre location est en cours','computeWork','computeEnd']);
  assert.deepEqual(await shown('COMPLETED'),['Location terminée']);
});
