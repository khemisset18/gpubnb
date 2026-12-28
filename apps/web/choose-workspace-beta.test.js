import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const app=readFileSync(new URL('./choose-workspace.js',import.meta.url),'utf8');

function browser({limit=30, quote='0', responseStatus=200, prepError, minutes='30'}={}){
  const calls=[];
  const message={textContent:'',append(node){this.link=node},focus(){this.focused=true}};
  const location={search:''};
  const sandbox={
    window:{ GPUBNB_API_URL:'/api' }, location, URLSearchParams, Date, setTimeout,
    document:{ querySelector(){return message},createElement(){return {}} },
    crypto:{randomUUID:()=> 'demo-idempotency-key'},
    prompt:()=>minutes,
    fetch:async(path,options)=>{
      calls.push({path,body:options.body&&JSON.parse(options.body)});
      const reply=(status,data)=>({status,ok:status<400,json:async()=>data});
      if(path==='/api/auth/me')return reply(200,{user:{id:'connected-account'}});
      if(path==='/api/bookings')return responseStatus===200?reply(200,{id:'booking-demo',quotedLamports:quote}):
        reply(responseStatus,{error:responseStatus===403?'admission_denied':'server_error'});
      if(path.endsWith('/workspace-sessions'))return prepError?reply(409,{error:prepError}):reply(200,{id:'compute'});
      throw new Error('Unexpected request: '+path);
    },
  };
  const prepare=runInNewContext(app+'\n;prepareSelected;',sandbox);
  const button={disabled:false};
  const listing={id:'listing-demo',freeComputeBeta:limit};
  return {calls,message,button,location,run:()=>prepare(listing,{name:'Compute',slug:'compute'},button)};
}
test('in Devnet demo mode the UI sends an explicit experimental intent and never opens payment',async()=>{
  const ui=browser();
  await ui.run();
  assert.equal(ui.calls[1].body.freeComputeBeta,true);
  assert.equal(ui.calls[1].body.admissionProfile,'EXPERIMENTAL');
  assert.equal(Date.parse(ui.calls[1].body.endsAt)-Date.parse(ui.calls[1].body.startsAt),1_800_000);
  assert.equal(ui.calls[2].body.workspaceSlug,'compute');
  assert.equal(ui.location.href,'bookings.html');
  assert.deepEqual(ui.calls.map(x=>x.path),['/api/auth/me','/api/bookings','/api/bookings/booking-demo/workspace-sessions']);
});
test('a positive returned quote never launches the advertised free trial or enables a duplicate',async()=>{
  const ui=browser({quote:'1'});
  await ui.run();
  assert.equal(ui.calls.length,2);
  assert.equal(ui.button.disabled,true);
  assert.match(ui.message.textContent,/tarif de 0 SOL/);
  assert.equal(ui.message.link.href,'bookings.html');
});
test('non-demo listings keep the Open contract and never receive the beta flag',async()=>{
  const ui=browser({limit:null,quote:'1'});
  await ui.run();
  assert.equal(ui.calls[1].body.admissionProfile,'OPEN');
  assert.equal(Object.hasOwn(ui.calls[1].body,'freeComputeBeta'),false);
});
test('a server refusal is shown and an unknown or existing booking is not duplicated',async()=>{
  const denied=browser({responseStatus:403});
  await denied.run();
  assert.match(denied.message.textContent,/Essai gratuit non admis/);
  assert.equal(denied.calls.length,2);
  const unsure=browser({responseStatus:500});
  await unsure.run();
  assert.equal(unsure.button.disabled,true);
  assert.equal(unsure.message.link.href,'bookings.html');
  const existing=browser({prepError:'workload_not_ready'});
  await existing.run();
  assert.equal(existing.button.disabled,true);
  assert.match(existing.message.textContent,/workload_not_ready/);
});

test('details are browse-only and respect both the 4 Go cap and the actual GPU',()=>{
  const explore=runInNewContext(app+'\n;canExploreWorkspace;',{
    window:{ GPUBNB_API_URL:'/api' },location:{search:''},URLSearchParams,
    document:{querySelector(){return {}}},
  });
  assert.equal(explore({minimum:{vramMiB:4096}},4096),true);
  assert.equal(explore({minimum:{vramMiB:4096}},2048),false);
  assert.equal(explore({minimum:{vramMiB:6144}},8192),false);
  assert.equal(explore({minimum:{}},4096),true);
  assert.equal(explore({},4096),false);
});
test('a card open to free rental goes straight to its page, never to the closed paid path',async()=>{
  const opened=[];
  const node={append(){},replaceChildren(){},focus(){}};
  runInNewContext(app,{window:{GPUBNB_API_URL:'/api'},URLSearchParams,setTimeout,
    location:{search:'?listing=listing1',replace:url=>opened.push(url)},
    document:{querySelector:()=>node,createElement:()=>node},
    fetch:async()=>({ok:true,status:200,json:async()=>({id:'listing1',freeRentalRequests:true})})});
  await new Promise(resolve=>setTimeout(resolve,20));
  assert.deepEqual(opened,['free-rental.html?listing=listing1']);
});
