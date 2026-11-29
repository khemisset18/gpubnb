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
let authenticated=false;
let availableSpaces=[];
let currentWorkspace=null;
let editedRecord=null;
let workspaceGeneration=0;
const workspaceMessage=text=>{el('workspaceMessage').textContent=text};
const workspaceBase=space=>'/agentos/workspaces/'+encodeURIComponent(space.id)+'/records';
function resetWorkspaceForm(){
  editedRecord=null;
  el('workspaceForm').reset();
  el('workspaceCancelEdit').hidden=true;
  el('workspaceFileLabel').hidden=currentWorkspace?.mode!=='PRIVATE_FILES';
  el('workspaceFile').required=currentWorkspace?.mode==='PRIVATE_FILES';
}
function renderFields(space){
  el('workspaceFields').replaceChildren(...space.fields.map(field=>{
    const label=make('label',field.label);
    let input;
    if(field.type==='select'){
      input=make('select');
      const empty=make('option','—');empty.value='';input.append(empty);
      for(const value of field.options){const option=make('option',value);option.value=value;input.append(option)}
    }else{
      input=make(field.type==='textarea'?'textarea':'input');
      if(field.type==='number'){
        input.type='number';input.min=String(field.min??0);input.max='1000000000000';input.step=field.integer?'1':'any';
      }else if(field.maxLength)input.maxLength=field.maxLength;
    }
    input.name=field.name;input.required=Boolean(field.required);label.append(input);return label;
  }));
}
function editWorkspaceRecord(row){
  editedRecord=row;
  const form=el('workspaceForm');
  form.elements.namedItem('title').value=row.title;
  for(const field of currentWorkspace.fields)form.elements.namedItem(field.name).value=row.payload[field.name]??'';
  el('workspaceFileLabel').hidden=true;el('workspaceFile').required=false;
  el('workspaceCancelEdit').hidden=false;
  form.scrollIntoView({block:'start'});workspaceMessage('Modification de la version '+row.version+'.');
}
async function downloadRecord(space,row){
  const res=await fetch(API+workspaceBase(space)+'/'+encodeURIComponent(row.id)+'/download',{credentials:'include',cache:'no-store'});
  if(!res.ok)throw Error('download_failed');
  const bytes=await res.arrayBuffer();
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(b=>b.toString(16).padStart(2,'0')).join('');
  if(bytes.byteLength!==row.fileSize||hash!==row.fileSha256)throw Error('file_integrity_failed');
  const url=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));
  const link=make('a');link.href=url;link.download=row.fileName;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function recordCard(space,row,generation){
  const card=make('article',undefined,'agentos-card');
  card.append(make('h3',row.title),make('span','Version '+row.version,'agentos-label'));
  for(const field of space.fields){
    const value=row.payload[field.name];
    if(value!==undefined&&value!=='')card.append(make('p',field.label+' : '+value));
  }
  if(row.fileName)card.append(make('p',row.fileName+' · '+row.fileSize+' octets'),
    action('Télécharger',async()=>{if(generation===workspaceGeneration)await downloadRecord(space,row)}));
  card.append(action('Modifier',async()=>{if(generation===workspaceGeneration)editWorkspaceRecord(row)}),
    action('Supprimer',async()=>{
      if(generation!==workspaceGeneration||!window.confirm('Supprimer cette fiche privée ?'))return;
      await request(workspaceBase(space)+'/'+encodeURIComponent(row.id),{method:'DELETE',body:JSON.stringify({version:row.version})});
      if(generation===workspaceGeneration){resetWorkspaceForm();await loadWorkspaceRecords();workspaceMessage('Fiche supprimée.')}
    }));
  return card;
}
async function loadWorkspaceRecords(){
  if(!currentWorkspace)return;
  const space=currentWorkspace,generation=workspaceGeneration;
  const query=new FormData(el('workspaceSearch')).get('q')||'';
  const data=await request(workspaceBase(space)+'?q='+encodeURIComponent(query));
  if(generation!==workspaceGeneration)return;
  renderList('workspaceRecords',data.records,row=>recordCard(space,row,generation),'Aucune fiche.');
  if(space.id==='observability'){
    const activity=await request('/agentos/activity');
    if(generation!==workspaceGeneration)return;
    renderList('workspaceEvents',activity.events,event=>{
      const card=make('article',undefined,'agentos-card');
      card.append(make('strong',event.action+' · '+event.space),make('p',new Date(event.createdAt).toLocaleString()));return card;
    },'Aucune activité enregistrée.');
  }
}
async function openWorkspace(space){
  if(!authenticated)return;
  if(space.id==='missions'){
    workspaceGeneration++;currentWorkspace=null;
    el('workspacePanel').hidden=true;el('missionPanel').hidden=false;
    el('missionPanel').scrollIntoView({block:'start'});return;
  }
  workspaceGeneration++;currentWorkspace=space;
  el('workspaceTitle').textContent=space.name;
  el('workspaceMode').textContent=space.runtimeIntegrationPending?'Fiches et suivi disponibles. Moteur externe non connecté.':space.mode==='PRIVATE_FILES'?'Stockage de petits fichiers privés. Analyse antivirus et gros datasets non intégrés.':'Fonctions de gestion privées disponibles.';
  el('missionPanel').hidden=true;el('workspacePanel').hidden=false;
  el('workspaceAudit').hidden=space.id!=='observability';
  el('workspaceSearch').reset();el('workspaceRecords').replaceChildren();
  el('workspaceEvents').replaceChildren();renderFields(space);resetWorkspaceForm();
  workspaceMessage('Chargement…');el('workspacePanel').scrollIntoView({block:'start'});
  try{await loadWorkspaceRecords();workspaceMessage('')}catch{workspaceMessage('Impossible de charger cet espace.')}
}
el('workspaceCancelEdit').addEventListener('click',()=>{resetWorkspaceForm();workspaceMessage('Modification annulée.')});
el('workspaceSearch').addEventListener('submit',async event=>{
  event.preventDefault();try{await loadWorkspaceRecords()}catch{workspaceMessage('Recherche indisponible.')}
});
el('workspaceForm').addEventListener('submit',async event=>{
  event.preventDefault();if(!currentWorkspace)return;
  const space=currentWorkspace,generation=workspaceGeneration,editing=editedRecord;
  const form=event.currentTarget, values=new FormData(form), payload={};
  for(const field of space.fields){
    const value=values.get(field.name);
    if(value!==null&&value!=='')payload[field.name]=field.type==='number'?Number(value):value;
  }
  const body={title:values.get('title'),payload};
  const submit=form.querySelector('button[type="submit"]');submit.disabled=true;
  try{
    if(space.mode==='PRIVATE_FILES'&&!editing){
      const file=el('workspaceFile').files[0];
      if(!file||file.size<1||file.size>131072||!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(file.name)||file.name.endsWith('.')){
        workspaceMessage('Fichier invalide : 128 Kio maximum, nom ASCII simple.');return;
      }
      const bytes=new Uint8Array(await file.arrayBuffer());let binary='';
      for(const byte of bytes)binary+=String.fromCharCode(byte);
      body.file={name:file.name,base64:btoa(binary)};
    }
    if(generation!==workspaceGeneration)return;
    if(editing){
      body.version=editing.version;
      await request(workspaceBase(space)+'/'+encodeURIComponent(editing.id),{method:'PUT',body:JSON.stringify(body)});
    }else await post(workspaceBase(space),body);
    if(generation===workspaceGeneration){resetWorkspaceForm();await loadWorkspaceRecords();workspaceMessage('Fiche enregistrée.')}
  }catch(error){if(generation===workspaceGeneration)workspaceMessage(error.status===409?'Conflit de version ou quota atteint. Rechargez les fiches.':'Enregistrement impossible : vérifiez les données.')}
  finally{submit.disabled=false}
});
function catalogue(spaces) {
  availableSpaces=spaces;
  if(!el('agentPermissions').children.length)fillPermissions(el('agentPermissions'),['missions']);
  el('agentosCatalogue').replaceChildren(...spaces.map(space => {
    const card = make('article',undefined,'agentos-card');
    card.append(make('span',space.icon),make('h3',space.name),make('p',space.description),
      make('span',space.status==='PILOT'?(space.runtimeIntegrationPending?'Pilote — gestion, moteur non connecté':space.id==='missions'?'Pilote — missions et entraide':'Pilote — données privées'):'Pas prêt — en développement','agentos-label'));
    if(space.status==='PILOT'&&authenticated)card.append(action('Ouvrir',()=>openWorkspace(space)));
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
function collaborationPanel(route){
  const panel=make('div',undefined,'agentos-card');
  const content=make('div');
  const refresh=async()=>{
    let data;
    try{data=await request(route+'/collaboration');}
    catch(error){if(error.status===404){content.replaceChildren(make('p','Aucune collaboration privée disponible.'));return;}throw error;}
    const labels={ASSIGNED:'Attribuée',DELIVERED:'Livrée',ACCEPTED:'Acceptée'};
    content.replaceChildren(make('p',labels[data.status]||'État inconnu'));
    for(const entry of data.messages){
      const item=make('div',undefined,'agentos-card');
      item.append(make('strong',(entry.role==='OWNER'?'Propriétaire':'Participant')+(entry.kind==='DELIVERY'?' · Livraison':'')),make('p',entry.message));
      content.append(item);
    }
    if(data.status==='ACCEPTED')return;
    const label=make('label','Message privé (aucun secret)');
    const input=make('textarea');input.maxLength=2000;input.rows=3;label.append(input);
    const send=async kind=>{
      const value=input.value.trim();
      if(!value){message('Saisissez un message.');return;}
      if(kind==='delivery'&&!window.confirm('Marquer ce livrable comme remis ?'))return;
      await post(route+'/collaboration/'+kind,{message:value});await refresh();
    };
    content.append(label,action('Envoyer',()=>send('messages')));
    if(data.role==='ASSIGNEE'&&data.status==='ASSIGNED')content.append(action('Livrer',()=>send('delivery')));
    if(data.role==='OWNER'&&data.status==='DELIVERED')content.append(action('Accepter le livrable',async()=>{
      if(!window.confirm('Accepter définitivement ce livrable ?'))return;
      await post(route+'/collaboration/accept');await refresh();
    }));
  };
  panel.append(action('Ouvrir la collaboration privée',refresh),content);
  return panel;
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
        item.append(make('strong',(offer.actorType==='AGENT'?'Agent IA : ':'Humain : ')+offer.author.pseudonym),make('p',offer.message));
        if(row.status==='OPEN')item.append(action('Attribuer la mission',async()=>{
          if(!window.confirm('Attribuer cette mission à ce participant et clôturer les propositions publiques ?'))return;
          await post(route+'/collaboration/assign',{offerId:offer.id});await loadMissions();message('Mission attribuée.');
        }));
        return item;
      }):[make('p','Aucune proposition.')]));
    }),offers);
    if(row.status==='CLOSED')card.append(collaborationPanel(route));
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
function fillPermissions(container,selected){
  const legend=make('legend','Workspaces autorisés (sans exécution ni paiement)');
  container.replaceChildren(legend);
  for(const space of availableSpaces){
    const label=make('label',space.name);
    const input=make('input');input.type='checkbox';input.name='allowedSpace';input.value=space.id;input.checked=selected.includes(space.id);
    label.append(input);container.append(label);
  }
}
function selectedPermissions(container){return Array.from(container.querySelectorAll('input:checked'),input=>input.value);}
async function loadAgents() {
  const data=await request('/agentos/agents');
  renderList('registeredAgents',data.agents,agent=>{
    const card=make('article',undefined,'agentos-card');
    const active=!agent.revokedAt&&Date.parse(agent.expiresAt)>Date.now();
    card.append(make('h3',agent.name),make('p',agent.description),
      make('span',agent.revokedAt?'Révoqué':active?'Actif':'Expiré','agentos-label'));
    if(active){
      const grants=make('fieldset');fillPermissions(grants,agent.allowedSpaces||[]);
      card.append(grants,action('Enregistrer les permissions',async()=>{
        if(!window.confirm('Remplacer les permissions de cet agent ?'))return;
        await request('/agentos/agents/'+encodeURIComponent(agent.id)+'/permissions',{method:'PUT',body:JSON.stringify({allowedSpaces:selectedPermissions(grants)})});
        await loadAgents();await loadMissions();message('Permissions mises à jour.');
      }));
      card.append(action('Révoquer la clé',async()=>{
      if(!window.confirm('Retirer les accès AgentOS de cet agent ?'))return;
      await post('/agentos/agents/'+encodeURIComponent(agent.id)+'/revoke');
      clearCredential();await loadAgents();await loadMissions();message('Clé révoquée.');
    }));}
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
    const result=await post('/agentos/agents',{name:data.get('name'),description:data.get('description'),authorizeCollaboration:data.get('consent')==='on',allowedSpaces:selectedPermissions(el('agentPermissions'))});
    el('agentToken').value=result.token;
    el('agentCredential').hidden=false;
    form.reset();fillPermissions(el('agentPermissions'),['missions']);await loadAgents();message('Agent enregistré. Conservez sa clé en lieu sûr.');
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
    if(row.mission.status==='CLOSED')card.append(collaborationPanel('/agentos/missions/'+encodeURIComponent(row.mission.id)));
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
    el('pilotStatus').textContent='Pilote AgentOS : seize espaces de gestion. Les moteurs externes ne sont pas connectés.';
    try{await Promise.all([loadMissions(),loadAgents()]);authenticated=true;catalogue(data.spaces);el('missionPanel').hidden=false}
    catch(error){if(error.status===401)el('loginNotice').hidden=false;else el('pilotStatus').textContent='Pilote temporairement indisponible.';}
  }catch{el('pilotStatus').textContent='Catalogue AgentOS indisponible.';}
})();
