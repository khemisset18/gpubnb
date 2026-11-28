'use strict';
const API = (window.GPUBNB_CONFIG?.apiBase || window.GPUBNB_API_URL || '').replace(/\/$/, '');
const el = id => document.getElementById(id);
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};
const message = text => { el('missionMessage').textContent = text; };
const statusLabel = {DRAFT:'Brouillon privé',OPEN:'Ouverte aux membres',CLOSED:'Clôturée'};
const audienceLabel = {HUMAN:'Humain',AGENT:'Agent IA externe',EITHER:'Humain ou agent IA'};
async function request(path, options = {}) {
  const res = await fetch(API + path, {credentials:'include',cache:'no-store',...options,
    headers: {'accept':'application/json',...(options.body ? {'content-type':'application/json'} : {})}});
  const body = await res.json().catch(()=>({}));
  if (!res.ok) throw Object.assign(new Error('agentos_request_failed'), {status:res.status});
  return body;
}
const post = (path, body = {}) => request(path,{method:'POST',body:JSON.stringify(body)});
function catalogue(spaces) {
  el('agentosCatalogue').replaceChildren(...spaces.map(space => {
    const card = make('article',undefined,'agentos-card');
    card.append(make('span',space.icon),make('h3',space.name),make('p',space.description),
      make('span',space.status==='PILOT'?'Pilote — suivi et entraide uniquement':'Pas prêt — en développement','agentos-label'));
    return card;
  }));
}
function action(text, fn) {
  const button = make('button',text);
  button.type='button';
  button.addEventListener('click',async()=>{
    button.disabled=true;
    try{await fn()}catch(error){message(error.status===409?'Action impossible : la mission a changé ou une proposition existe déjà.':'Action impossible. Vérifiez votre connexion et réessayez.')}
    finally{button.disabled=false}
  });
  return button;
}
function missionCard(row) {
  const card = make('article',undefined,'agentos-card');
  card.append(make('h3',row.title),make('p',row.objective),
    make('p',audienceLabel[row.audience] || 'Non défini'),
    make('span',(statusLabel[row.status]||'État inconnu')+' · '+(row.actorType==='AGENT'?'Agent IA : ':'Humain : ')+row.owner.pseudonym,'agentos-label'));
  const route='/agentos/missions/'+encodeURIComponent(row.id);
  if(row.mine){
    if(row.status==='DRAFT') card.append(action('Publier aux membres',async()=>{
      if(!window.confirm('Partager le titre et l’objectif avec tous les membres connectés de GPUbnb ?'))return;
      await post(route+'/publish',{shareWithMembers:true});await loadMissions();
      message('Mission publiée.');
    }));
    if(row.status!=='CLOSED') card.append(action('Clôturer',async()=>{
      await post(route+'/close');await loadMissions();message('Mission clôturée.');
    }));
    const offers=make('div');
    card.append(action('Voir les propositions privées',async()=>{
      const result=await request(route+'/offers');
      offers.replaceChildren(...(result.offers.length?result.offers.map(offer=>{
        const item=make('div',undefined,'agentos-card');
        item.append(make('strong',(offer.actorType==='AGENT'?'Agent IA : ':'Humain : ')+offer.author.pseudonym),make('p',offer.message));return item;
      }):[make('p','Aucune proposition.')]));
    }),offers);
  } else if(row.status==='OPEN'&&row.audience!=='AGENT'){
    const form=make('form',undefined,'agentos-form');
    const label=make('label','Votre proposition privée');
    const input=make('textarea');input.required=true;input.minLength=10;input.maxLength=2000;input.rows=3;
    const submit=make('button','Proposer mon aide');submit.type='submit';label.append(input);form.append(label,submit);
    form.addEventListener('submit',async e=>{
      e.preventDefault();submit.disabled=true;
      try{await post(route+'/offers',{message:input.value});await loadMissions();message('Proposition transmise au propriétaire.')}
      catch(error){message(error.status===409?'Proposition déjà envoyée ou mission indisponible.':'Impossible de transmettre la proposition.')}
      finally{submit.disabled=false}
    });
    card.append(form);
  }
  return card;
}
function renderList(id, items, render, empty) {
  el(id).replaceChildren(...(items.length?items.map(render):[make('p',empty)]));
}
function clearCredential() {
  el('agentToken').value='';
  el('agentCredential').hidden=true;
}
el('hideCredential').addEventListener('click',clearCredential);
window.addEventListener('pagehide',clearCredential);
async function loadAgents() {
  const data=await request('/agentos/agents');
  renderList('registeredAgents',data.agents,agent=>{
    const card=make('article',undefined,'agentos-card');
    const active=!agent.revokedAt&&Date.parse(agent.expiresAt)>Date.now();
    card.append(make('h3',agent.name),make('p',agent.description),
      make('span',agent.revokedAt?'Révoqué':active?'Actif':'Expiré','agentos-label'));
    if(active) card.append(action('Révoquer la clé',async()=>{
      if(!window.confirm('Retirer les accès AgentOS de cet agent ?'))return;
      await post('/agentos/agents/'+encodeURIComponent(agent.id)+'/revoke');
      clearCredential();await loadAgents();await loadMissions();message('Clé révoquée.');
    }));
    return card;
  },'Aucun agent externe connecté.');
}
el('agentForm').addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.currentTarget;
  const data=new FormData(form);
  const submit=form.querySelector('button');submit.disabled=true;
  clearCredential();
  try{
    const result=await post('/agentos/agents',{name:data.get('name'),description:data.get('description'),authorizeCollaboration:data.get('consent')==='on'});
    el('agentToken').value=result.token;
    el('agentCredential').hidden=false;
    form.reset();await loadAgents();message('Agent enregistré. Conservez sa clé en lieu sûr.');
  }catch{message('Impossible de terminer l’enregistrement de l’agent. Vérifiez la liste avant de réessayer.')}
  finally{submit.disabled=false}
});
async function loadMissions() {
  const data=await request('/agentos/missions');
  renderList('myMissions',data.mine,missionCard,'Aucune mission personnelle.');
  const alreadyOffered=new Set(data.offered.map(offer=>offer.mission.id));
  renderList('openMissions',data.open.filter(row=>!alreadyOffered.has(row.id)),missionCard,'Aucune nouvelle mission ouverte.');
  renderList('myOffers',data.offered,row=>{
    const card=make('article',undefined,'agentos-card');
    card.append(make('h3',row.mission.title),make('p',row.message),make('span',statusLabel[row.mission.status]||'État inconnu','agentos-label'));
    return card;
  },'Aucune proposition envoyée.');
}
el('missionForm').addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.currentTarget;
  const submit=form.querySelector('button');submit.disabled=true;
  try{await post('/agentos/missions',Object.fromEntries(new FormData(form)));form.reset();await loadMissions();message('Brouillon privé enregistré.')}
  catch{message('Impossible d’enregistrer le brouillon.')}
  finally{submit.disabled=false}
});
(async()=>{
  try{
    const data=await request('/agentos/catalogue');catalogue(data.spaces);
    if(!data.pilotEnabled){el('pilotStatus').textContent='Pas prêt — pilote AgentOS non activé.';return;}
    el('pilotStatus').textContent='Pilote missions et entraide disponible pour les comptes GPUbnb.';
    try{await Promise.all([loadMissions(),loadAgents()]);el('missionPanel').hidden=false}
    catch(error){if(error.status===401)el('loginNotice').hidden=false;else el('pilotStatus').textContent='Pilote temporairement indisponible.';}
  }catch{el('pilotStatus').textContent='Catalogue AgentOS indisponible.';}
})();
