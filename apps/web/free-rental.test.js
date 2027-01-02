import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const code = readFileSync(new URL('./free-rental.js',import.meta.url),'utf8');
const makeNode = tag => ({ tag, children:[], textContent:'', value:'', disabled:false, hidden:true, handlers:{},
  append(...items){ this.children.push(...items); }, replaceChildren(...items){ this.children=items; },
  addEventListener(event,fn){ this.handlers[event]=fn; } });
const flat = node => [node, ...node.children.flatMap(flat)];
const settle = async () => { for (let i=0;i<12;i++) await new Promise(resolve=>setImmediate(resolve)); };

async function page({ data={}, search='?listing=listing1', refuse, wallet }={}) {
  const calls=[];
  const opened=[]; let tick;
  const nodes=Object.fromEntries(['freeMessage','freeSend','freeRequest','freeRequestSection','freeOwnerSection','freeListings',
    'freeRows','freeSpace','freeSpaceNote','freeDuration','freeStart','freeName'].map(id=>['#'+id,makeNode(id)]));
  const result={ acceptanceAvailable:true, listings:[], requests:[], ...data };
  runInNewContext(code,{ URLSearchParams, Date, location:{search,assign:url=>opened.push(url)}, TextEncoder, window:{GPUBNB_API_URL:'/api',GPUBNB_GATEWAY_URL:'https://gateway.test/',phantom:wallet&&{solana:wallet}}, setInterval:fn=>{ tick=fn; return 1; },
    document:{ querySelector:s=>nodes[s], createElement:makeNode },
    fetch:async(path,options)=>{
      calls.push({path,method:options.method,body:options.body&&JSON.parse(options.body)});
      if (path.endsWith('/workspace/access')) { const ready=result.access; return {ok:!!ready,status:409,json:async()=>ready||{error:'gateway_not_ready'}}; }
      if (path.endsWith('/bookings/b1/workspace')) return {ok:true,json:async()=>({canOpen:!!result.access})};
      if (path.endsWith('/auth/nonce')) return {ok:true,json:async()=>({message:'sign-in text'})};
      if (path.endsWith('/auth/verify')) { refuse=null; return {ok:true,json:async()=>({ok:true})}; }
      if (refuse && (options.method!=='GET' || refuse.always)) return {ok:false,status:refuse.status,json:async()=>({error:refuse.error})};
      return {ok:true,json:async()=>result};
    } });
  await settle();
  const labels=()=>flat(nodes['#freeRows']).map(item=>item.textContent);
  return { nodes, calls, labels, opened, result, tick:async()=>{ tick(); await settle(); }, find:text=>flat(nodes['#freeRows']).concat(flat(nodes['#freeListings'])).find(item=>item.textContent===text) };
}
const base={ id:'req1', status:'PENDING', durationMinutes:30, listingTitle:'GTX 1650', renterName:'Satoshi',
  startsOnAcceptance:true, startsAt:new Date(Date.now()+3e6).toISOString(), expiresAt:new Date(Date.now()+3e6).toISOString(), session:null };

test('a renter asks for a duration without a date, and nothing financial is sent',async()=>{
  const ui=await page();
  assert.equal(ui.nodes['#freeRequestSection'].hidden,false);
  ui.nodes['#freeDuration'].value='30';
  ui.nodes['#freeName'].value=' Léa ';
  ui.nodes['#freeRequest'].handlers.submit({preventDefault(){}});
  await settle();
  const post=ui.calls.find(call=>call.method==='POST');
  assert.equal(post.path,'/api/staging/free-rental-listings/listing1/requests');
  assert.deepEqual(post.body,{durationMinutes:30,space:'compute',name:'Léa'});
});
test('only the owner sees the decision buttons, and accepting posts that decision',async()=>{
  assert.equal((await page({data:{requests:[{...base,role:'renter'}]}})).find('Accepter'),undefined);
  const ui=await page({data:{requests:[{...base,role:'owner'}]}});
  ui.find('Accepter').handlers.click();
  await settle();
  const post=ui.calls.find(call=>call.method==='POST');
  assert.equal(post.path,'/api/staging/free-rental-requests/req1/decision');
  assert.deepEqual(post.body,{decision:'ACCEPT'});
});
test('the owner sees the name given by a friend as the friend wrote it, and the account beside it',async()=>{
  const named={...base,renterLabel:'<b>Léa</b>'};
  const ui=await page({data:{requests:[{...named,role:'owner'}]}});
  assert.ok(ui.labels().some(text=>text?.includes('« <b>Léa</b> » (compte Satoshi)')));
  assert.ok(!(await page({data:{requests:[{...named,role:'renter'}]}})).labels().some(text=>text?.includes('Léa')));
});
test('acceptance stays disabled while the runtime is not qualified',async()=>{
  const ui=await page({data:{acceptanceAvailable:false,requests:[{...base,role:'owner'}]}});
  assert.equal(ui.find('Accepter').disabled,true);
  assert.equal(ui.find('Refuser').disabled,false);
});
test('an accepted request leads its renter, not the owner, to the Compute session',async()=>{
  const accepted={...base,status:'ACCEPTED',session:{id:'s1',status:'READY'}};
  const renter=await page({data:{requests:[{...accepted,role:'renter'}]}});
  assert.equal(renter.find('Ouvrir mon espace').href,'compute-batch.html?id=s1');
  const owner=await page({data:{requests:[{...accepted,role:'owner'}]}});
  assert.equal(owner.find('Ouvrir mon espace'),undefined);
  assert.ok(owner.find('Arrêter la session'));
});
test('an owner cannot ask for the own card and can open the listing to free requests',async()=>{
  const ui=await page({data:{listings:[{id:'listing1',title:'GTX',freeRentalEnabled:false}]}});
  assert.equal(ui.nodes['#freeRequestSection'].hidden,true);
  ui.find('Ouvrir à la location gratuite').handlers.click();
  await settle();
  assert.deepEqual(ui.calls.find(call=>call.method==='PUT').body,{enabled:true});
});
test('the reason of a refusal is shown; signed-out visitors get a sign-in link',async()=>{
  const ui=await page({refuse:{status:409,error:'free_rental_disabled'}});
  ui.nodes['#freeDuration'].value='30'; ui.nodes['#freeName'].value='Léa';
  ui.nodes['#freeRequest'].handlers.submit({preventDefault(){}});
  await settle();
  assert.match(ui.nodes['#freeMessage'].textContent,/n’accepte pas les demandes gratuites/);
  const out=await page({refuse:{always:true,status:401}});
  assert.equal(out.nodes['#freeMessage'].children[0].href,'auth.html?next=free-rental.html%3Flisting%3Dlisting1');
  assert.match(out.nodes['#freeMessage'].children[0].textContent,/Google/);
});

test('the space opens by itself once, only for the renter who was waiting for it',async()=>{
  const at=(role,status)=>[{...base,role,status:'ACCEPTED',session:{id:'s1',status}}];
  const renter=await page({data:{requests:[{...base,role:'renter'}]}});
  renter.result.requests=at('renter','PREPARING');
  await renter.tick();
  assert.deepEqual(renter.opened,[]);
  renter.result.requests=at('renter','READY');
  await renter.tick();
  await renter.tick();
  assert.deepEqual(renter.opened,['compute-batch.html?id=s1']);
  const owner=await page({data:{requests:at('owner','PREPARING')}});
  owner.result.requests=at('owner','READY');
  await owner.tick();
  assert.deepEqual(owner.opened,[]);
  assert.deepEqual((await page({data:{requests:at('renter','READY')}})).opened,[]);
});

test('a visitor signs in with Solana on the page, by a text and never a transaction',async()=>{
  const signed=[];
  const wallet={ connect:async()=>{}, publicKey:{toString:()=>'WalletAddress'},
    signMessage:async bytes=>{ signed.push(new TextDecoder().decode(bytes)); return {signature:new Uint8Array([0,1,2])}; } };
  const ui=await page({wallet,refuse:{always:true,status:401}});
  const button=ui.nodes['#freeMessage'].children[1];
  assert.equal(button.textContent,'Se connecter avec Solana (facultatif)');
  await button.handlers.click();
  await settle();
  assert.deepEqual(signed,['sign-in text']);
  const verify=ui.calls.find(call=>call.path==='/api/auth/verify');
  assert.deepEqual(verify.body,{wallet:'WalletAddress',message:'sign-in text',signature:'15T'});
  assert.equal(ui.nodes['#freeMessage'].textContent,'Compte connecté.');
  assert.equal(ui.nodes['#freeSend'].disabled,false);
});

test('VS Code is offered first when the server has it, and is what the renter asks for',async()=>{
  const ui=await page({data:{spaces:['compute','developer']}});
  assert.deepEqual(ui.nodes['#freeSpace'].children.filter(option=>!option.disabled).map(option=>option.value),['developer','compute']);
  assert.match(ui.nodes['#freeSpaceNote'].textContent,/propriétaire doit vous accepter/);
  ui.nodes['#freeDuration'].value='30'; ui.nodes['#freeName'].value='Léa';
  ui.nodes['#freeRequest'].handlers.submit({preventDefault(){}});
  await settle();
  assert.equal(ui.calls.find(call=>call.method==='POST').body.space,'developer');
  assert.deepEqual((await page()).nodes['#freeSpace'].children.filter(option=>!option.disabled).map(option=>option.value),['compute']);
});

test('VS Code opens by itself once its gateway answers, and only on the gateway',async()=>{
  const at=status=>[{...base,role:'renter',space:'developer',bookingId:'b1',status:'ACCEPTED',session:{id:'s1',status}}];
  const ui=await page({data:{requests:at('PREPARING')}});
  assert.equal(ui.find('Ouvrir mon espace'),undefined);
  ui.result.requests=at('READY');
  await ui.tick();
  assert.deepEqual(ui.opened,[]);
  assert.equal(ui.calls.some(call=>call.path.endsWith('/workspace/access')),false);
  ui.result.access={openPath:'/workspace-gateway/s1?grant=g'};
  await ui.tick();
  await ui.tick();
  assert.deepEqual(ui.opened,['https://gateway.test/workspace-gateway/s1?grant=g']);
  assert.equal(ui.calls.filter(call=>call.path.endsWith('/workspace/access')).length,1);

  const forged=await page({data:{requests:at('PREPARING'),access:{openPath:'//evil.test/x'}}});
  forged.result.requests=at('READY');
  await forged.tick();
  assert.deepEqual(forged.opened,[]);
});

test('every other work space is offered with its own note and opens like VS Code',async()=>{
  const all=['compute','developer','data','ai','video','audio','security-lab','gaming','cloud-desktop','creator','mobile','cad'];
  const ui=await page({data:{spaces:all}});
  assert.deepEqual(ui.nodes['#freeSpace'].children.filter(option=>!option.disabled).map(option=>option.value).sort(),[...all].sort());
  assert.deepEqual(ui.nodes['#freeSpace'].children.filter(option=>option.disabled).map(option=>option.textContent),['Machine virtuelle GPU — en création']);
  const notes=new Set();
  for(const space of all){
    ui.nodes['#freeSpace'].value=space;
    ui.nodes['#freeSpace'].handlers.change();
    const note=ui.nodes['#freeSpaceNote'].textContent;
    assert.doesNotMatch(note,/undefined/);
    assert.equal(/avec Internet/.test(note),space!=='compute');
    assert.doesNotMatch(note,/sans accès à Internet/);
    assert.match(note,/propriétaire doit vous accepter/);
    assert.equal(/pas encore été testé/.test(note),space==='mobile');
    notes.add(note);
  }
  assert.equal(notes.size,all.length);
  const at=status=>[{...base,role:'renter',space:'ai',bookingId:'b1',status:'ACCEPTED',session:{id:'s2',status}}];
  const ai=await page({data:{requests:at('PREPARING'),access:{openPath:'/workspace-gateway/s2?grant=g'}}});
  ai.result.requests=at('READY');
  await ai.tick();
  await ai.tick();
  assert.deepEqual(ai.opened,['https://gateway.test/workspace-gateway/s2?grant=g']);
});
