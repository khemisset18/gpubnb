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
async function renderLocalReleases(generation){
  if(generation!==workspaceGeneration)return;
  const panel=el('localReleaseContent'),base='/agentos/workspaces/deploy/releases';
  panel.replaceChildren(make('p','Services privés versionnés pour les cinq opérations locales autorisées. Aucun conteneur, domaine public, fournisseur payant ou déploiement externe.'));
  const form=make('form',undefined,'agentos-form'),title=make('input');
  title.name='title';title.required=true;title.maxLength=120;labeled(form,'Nom du service',title);
  labeled(form,'Opération initiale',localOperationSelect('operation','word-count'));
  const list=make('div',undefined,'agentos-list');
  const refresh=async()=>{
    const result=await request(base);
    if(generation!==workspaceGeneration)return;
    list.replaceChildren(...(result.releases.length?result.releases.map(row=>{
      const card=make('article',undefined,'agentos-card'),route=base+'/'+encodeURIComponent(row.id);
      card.append(make('h3',row.title),make('p',row.activeVersion===null?'Inactif':'Version active : '+row.activeVersion),make('p','Endpoint privé : POST '+route+'/invoke'));
      for(const version of row.versions){
        const item=make('div',undefined,'agentos-card');
        item.append(make('p','Version '+version.version+' · '+version.operation+(version.version===row.activeVersion?' · active':'')));
        if(version.version!==row.activeVersion)item.append(action('Activer cette version',async()=>{
          if(generation!==workspaceGeneration||!window.confirm('Activer cette version locale, en remplacement de la version actuelle ?'))return;
          await post(route+'/activate',{version:version.version,authorizeLocalActivation:true});await refresh();
        }));
        card.append(item);
      }
      if(row.versions.length<10){
        const update=make('form',undefined,'agentos-form');
        labeled(update,'Nouvelle opération',localOperationSelect('operation','normalize-text'));
        submitLocal(update,'Créer une nouvelle version inactive',async data=>{
          await post(route+'/versions',{operation:data.get('operation')});await refresh();
        },generation);
        card.append(update);
      }
      if(row.activeVersion!==null){
        const invoke=make('form',undefined,'agentos-form'),output=make('div');
        localTextarea(invoke,'text','Entrée du service (sans secret)',8000);
        submitLocal(invoke,'Appeler réellement le service',async data=>{
          const result=await post(route+'/invoke',{text:data.get('text')});
          if(generation===workspaceGeneration)output.replaceChildren(make('p','Version exécutée : '+result.version),make('pre',result.output));
        },generation);
        card.append(invoke,output,action('Désactiver',async()=>{
          if(generation!==workspaceGeneration||!window.confirm('Désactiver ce service ?'))return;
          await post(route+'/disable');await refresh();
        }));
      }else card.append(action('Supprimer',async()=>{
        if(generation!==workspaceGeneration||!window.confirm('Supprimer ce service et toutes ses versions ?'))return;
        await request(route,{method:'DELETE'});await refresh();
      }));
      return card;
    }):[make('p','Aucun service local créé.')]));
  };
  submitLocal(form,'Créer le service inactif',async data=>{
    await post(base,{title:data.get('title'),operation:data.get('operation')});
    if(generation===workspaceGeneration){form.reset();await refresh();}
  },generation);
  panel.append(form,action('Actualiser les services',refresh),list);await refresh();
}
const largeFileBase='/agentos/workspaces/files/uploads';
async function hashBuffer(bytes){
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(b=>b.toString(16).padStart(2,'0')).join('');
}
async function renderLargeFiles(generation){
  if(generation!==workspaceGeneration)return;
  const panel=el('largeFileContent'),data=await request(largeFileBase);
  if(generation!==workspaceGeneration)return;
  panel.replaceChildren(make('p','Fichiers privés : 8 Mio par fichier, 32 Mio réservés par compte pour ce stockage, en blocs vérifiés. Les transferts incomplets expirent après une heure. Aucun fichier n’est exécuté ni analysé par un antivirus.'));
  const status=make('p');status.setAttribute('role','status');
  const list=make('div',undefined,'agentos-list');
  const form=make('form',undefined,'agentos-form');
  const file=make('input');file.type='file';file.required=true;labeled(form,'Fichier à transférer ou reprendre',file);
  const refresh=async()=>{
    const result=await request(largeFileBase);
    if(generation!==workspaceGeneration)return;
    list.replaceChildren(...(result.uploads.length?result.uploads.map(row=>{
      const card=make('article',undefined,'agentos-card');
      card.append(make('h3',row.name),make('p',row.size+' octets · '+row.status),make('p','SHA-256 : '+row.sha256));
      if(row.status==='READY')card.append(action('Télécharger et vérifier',async()=>{
        if(generation!==workspaceGeneration)return;
        const buffer=new Uint8Array(row.size);
        const info=await request(largeFileBase+'/'+encodeURIComponent(row.id));
        if(info.chunks.length!==Math.ceil(row.size/result.chunkSize)||info.chunks.some((part,i)=>part.position!==i||part.size!==Math.min(result.chunkSize,row.size-i*result.chunkSize)))throw Error('invalid_chunk_manifest');
        for(const part of info.chunks){
          if(generation!==workspaceGeneration)return;
          const response=await fetch(API+largeFileBase+'/'+encodeURIComponent(row.id)+'/chunks/'+part.position,{credentials:'include',cache:'no-store'});
          if(!response.ok)throw Error('download_failed');
          const bytes=await response.arrayBuffer();
          if(bytes.byteLength!==part.size||await hashBuffer(bytes)!==part.sha256)throw Error('chunk_integrity_failed');
          buffer.set(new Uint8Array(bytes),part.position*result.chunkSize);
        }
        if(generation!==workspaceGeneration)return;
        if(await hashBuffer(buffer)!==row.sha256)throw Error('file_integrity_failed');
        const url=URL.createObjectURL(new Blob([buffer],{type:'application/octet-stream'}));
        const link=make('a');link.href=url;link.download=row.name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
      }));
      else card.append(make('p','Pour reprendre, sélectionnez de nouveau le même fichier.'));
      card.append(action('Supprimer',async()=>{
        if(generation!==workspaceGeneration||!window.confirm('Supprimer le fichier et tous ses blocs ?'))return;
        await request(largeFileBase+'/'+encodeURIComponent(row.id),{method:'DELETE'});await refresh();
      }));
      return card;
    }):[make('p','Aucun fichier transféré.')]));
  };
  submitLocal(form,'Transférer ou reprendre',async()=>{
    const selected=file.files[0];
    if(!selected||selected.size<1||selected.size>data.maxUploadBytes||!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(selected.name)||selected.name.endsWith('.')){
      status.textContent='Fichier invalide : 8 Mio maximum, nom ASCII simple.';return;
    }
    const digest=await hashBuffer(await selected.arrayBuffer());
    if(generation!==workspaceGeneration)return;
    const latest=await request(largeFileBase);
    if(generation!==workspaceGeneration)return;
    let manifest=latest.uploads.find(row=>row.status==='UPLOADING'&&row.name===selected.name&&row.size===selected.size&&row.sha256===digest);
    if(!manifest)manifest=await post(largeFileBase,{name:selected.name,size:selected.size,sha256:digest});
    const route=largeFileBase+'/'+encodeURIComponent(manifest.id),info=await request(route);
    const count=Math.ceil(selected.size/data.chunkSize);
    const previous=new Map(info.chunks.map(part=>[part.position,part]));
    for(let i=0;i<count;i++){
      if(generation!==workspaceGeneration)return;
      const bytes=new Uint8Array(await selected.slice(i*data.chunkSize,(i+1)*data.chunkSize).arrayBuffer());
      const sha256=await hashBuffer(bytes);
      if(previous.has(i)){
        if(previous.get(i).sha256!==sha256)throw Error('chunk_conflict');
      }else{
        let binary='';for(const byte of bytes)binary+=String.fromCharCode(byte);
        await request(route+'/chunks/'+i,{method:'PUT',body:JSON.stringify({base64:btoa(binary),sha256})});
      }
      status.textContent='Blocs vérifiés : '+(i+1)+' / '+count;
    }
    if(generation!==workspaceGeneration)return;
    await post(route+'/finalize');
    if(generation===workspaceGeneration){status.textContent='Fichier complet vérifié par le serveur.';form.reset();await refresh();}
  },generation);
  panel.append(form,status,action('Actualiser les fichiers',refresh),list);
  await refresh();
}
const approvedReadSpaces=new Set(['browser','tools','budgets']);
async function renderAuthenticatedConnectors(generation){
  const panel=el('connectorContent'),base='/agentos/workspaces/tools/connectors';
  const refresh=async()=>{
    const {connectors,retired,dailyLimit}=await request(base);
    if(generation!==workspaceGeneration)return;
    panel.replaceChildren(make('p',dailyLimit+' lectures HTTPS par jour à partager entre ce compte et ses agents.'));
    if(!connectors.length)panel.append(make('p','Aucun connecteur authentifié approuvé.'));
    for(const profile of connectors){
      const route=base+'/'+encodeURIComponent(profile.id),credential=profile.credential;
      const card=make('article',undefined,'agentos-card'),output=make('div');
      output.setAttribute('aria-live','polite');
      card.append(make('h4',profile.label),make('p',profile.url),make('p','Champs autorisés · '+profile.fields.join(', ')));
      const form=make('form',undefined,'agentos-form');
      const input=make('input');input.type='password';input.autocomplete='off';input.name='token';
      input.minLength=8;input.maxLength=2048;input.required=true;
      labeled(form,'Jeton du fournisseur en lecture seule',input);
      submitLocal(form,credential?'Remplacer le jeton':'Chiffrer et autoriser le jeton',async data=>{
        const token=data.get('token');form.reset();
        if(credential&&!window.confirm('Remplacer le jeton de '+profile.label+' et révoquer les délégations existantes ?'))return;
        await request(route+'/credential',{method:'PUT',body:JSON.stringify({
          token,version:credential?.version??null,authorizeCredentialUse:true,
        })});
        await refresh();
      },generation);
      card.append(form);
      if(credential){
        if(!credential.ready)card.append(make('p','Le jeton doit être remplacé pour cette configuration.'));
        card.append(action('Retirer le jeton',async()=>{
          if(!window.confirm('Retirer ce jeton et toutes ses délégations ?'))return;
          await request(route+'/credential',{method:'DELETE',body:JSON.stringify({version:credential.version})});
          await refresh();
        }));
      }
      if(credential?.ready){
        card.append(action('Lire '+profile.label,async()=>{
          if(!window.confirm('Autoriser la lecture authentifiée de '+profile.url+' ?'))return;
          const result=await post(route+'/read',{authorizeRead:true});
          if(generation===workspaceGeneration)output.replaceChildren(make('pre',JSON.stringify(result.values,null,2)));
        }),action('Choisir un agent à autoriser',async()=>{
          const {agents}=await request('/agentos/agents');
          if(generation!==workspaceGeneration)return;
          const grant=make('form',undefined,'agentos-form'),select=make('select');
          select.name='agentId';select.required=true;
          const prompt=make('option','Sélectionner un agent');prompt.value='';select.append(prompt);
          for(const agent of agents.filter(item=>!item.revokedAt&&Date.parse(item.expiresAt)>Date.now()&&item.allowedSpaces.includes('tools'))){
            const choice=make('option',agent.name);choice.value=agent.id;select.append(choice);
          }
          labeled(grant,'Agent avec accès API & connecteurs',select);
          localNumber(grant,'minutes','Durée en minutes',1,60,15);
          submitLocal(grant,'Autoriser la lecture de cette destination',async data=>{
            await post(route+'/grants',{agentId:data.get('agentId'),minutes:Number(data.get('minutes')),
              version:credential.version,authorizeReadOnly:true});
            await refresh();
          },generation);
          output.replaceChildren(grant);
        }));
        for(const grant of credential.grants){
          const row=make('div');
          row.append(make('p',grant.agent.name+' · '+new Date(grant.expiresAt).toLocaleString()),action('Révoquer la délégation',async()=>{
            await request(route+'/grants/'+encodeURIComponent(grant.agentId),{method:'DELETE'});await refresh();
          }));
          card.append(row);
        }
      }
      card.append(output);panel.append(card);
    }
    for(const entry of retired){
      const card=make('article',undefined,'agentos-card');
      card.append(make('p','Connecteur retiré · '+entry.id),action('Supprimer son ancien jeton',async()=>{
        if(!window.confirm('Supprimer le jeton de cette destination retirée ?'))return;
        await request(base+'/'+encodeURIComponent(entry.id)+'/credential',{method:'DELETE',
          body:JSON.stringify({version:entry.version})});
        await refresh();
      }));
      panel.append(card);
    }
  };
  await refresh();
}
async function renderApprovedReads(space,generation){
  if(generation!==workspaceGeneration)return;
  const panel=el('approvedReadContent'),base='/agentos/workspaces/'+encodeURIComponent(space.id);
  panel.replaceChildren();
  if(space.id==='budgets'){
    const quota=await request(base+'/read-quota');
    if(generation!==workspaceGeneration)return;
    const card=make('article',undefined,'agentos-card');
    card.append(make('h3','Quota réseau appliqué par le serveur'),make('p',quota.used+' / '+quota.limit+' tentatives consommées aujourd’hui (UTC)'),
      make('p',quota.remaining+' tentatives restantes pour le compte et tous ses agents. Les échecs sont comptabilisés.'),
      make('p','Ce quota ne constitue pas un plafond financier. Aucune dépense automatique n’est autorisée.'),
      action('Actualiser',()=>renderApprovedReads(space,generation)));
    panel.append(card);return;
  }
  const result=await request(base+'/read-endpoints');
  if(generation!==workspaceGeneration)return;
  panel.append(make('p','Lecture HTTPS uniquement des destinations fixes autorisées par l’administrateur. Aucun formulaire distant, identifiant, redirection ou script exécuté.'));
  if(!result.endpoints.length){panel.append(make('p','Aucune destination approuvée configurée. Le moteur reste fermé aux connexions externes.'));return;}
  for(const endpoint of result.endpoints){
    const card=make('article',undefined,'agentos-card'),output=make('div');
    card.append(make('h3',endpoint.label),make('p',endpoint.url),action('Lire la destination approuvée',async()=>{
      if(generation!==workspaceGeneration||!window.confirm('Effectuer cette lecture HTTPS ? Une tentative sera décomptée du quota réseau quotidien.'))return;
      output.replaceChildren(make('p','Lecture en cours…'));
      try{
        const data=await post(base+'/read-endpoints/'+encodeURIComponent(endpoint.id)+'/read',{authorizeRead:true});
        if(generation!==workspaceGeneration)return;
        // Never render untrusted upstream HTML as markup or execute scripts.
        output.replaceChildren(make('p',data.contentType+' · '+data.bytes+' octets · '+new Date(data.fetchedAt).toLocaleString()),make('pre',data.text));
      }catch(error){
        if(generation===workspaceGeneration)output.replaceChildren(make('p',error.status===429?'Quota réseau quotidien ou limite de débit atteint.':'Lecture refusée ou destination indisponible.'));
      }
    }),output);
    panel.append(card);
  }
}
async function renderTeamWorkflows(generation){
  if(generation!==workspaceGeneration)return;
  const panel=el('teamWorkflows'),base='/agentos/workspaces/multiagent/workflows';
  panel.replaceChildren();
  const [agents,existing]=await Promise.all([request('/agentos/agents'),request(base)]);
  if(generation!==workspaceGeneration)return;
  const eligible=agents.agents.filter(a=>!a.revokedAt&&Date.parse(a.expiresAt)>Date.now()&&a.allowedSpaces.includes('multiagent'));
  const strategyLabels={SEQUENTIAL:'Séquentiel',PARALLEL:'Parallèle',DAG:'Graphe de dépendances'};
  const failureLabels={LEASE_EXPIRED:'Délai dépassé',EXECUTION_FAILED:'Échec d’exécution',TEMPORARY_UNAVAILABLE:'Indisponibilité temporaire'};
  const list=make('div',undefined,'agentos-list');
  const refresh=async()=>{
    const result=await request(base);
    if(generation===workspaceGeneration)renderList(result.workflows);
  };
  function renderList(rows){
    list.replaceChildren(...(rows.length?rows.map(row=>{
      const card=make('article',undefined,'agentos-card');
      card.append(make('h3',row.title),make('p',row.objective),make('p',strategyLabels[row.strategy]+' · '+row.status));
      for(const step of row.steps){
        const item=make('div',undefined,'agentos-card');
        item.append(make('strong',step.position+'. '+step.agent.name+' · '+step.status),make('p',step.instruction));
        if(step.dependsOn?.length)item.append(make('p','Attend les étapes '+step.dependsOn.join(', ')));
        if(step.attempt)item.append(make('p','Tentative '+step.attempt+' sur 3'));
        if(step.leaseExpiresAt&&row.status==='RUNNING'){
          item.append(make('p','Échéance de la tentative · '+new Date(step.leaseExpiresAt).toLocaleString()));
        }
        if(step.lastFailure)item.append(make('p',failureLabels[step.lastFailure]));
        if(step.output!==null)item.append(make('p','Résultat transmis par l’agent'),make('pre',step.output));
        card.append(item);
      }
      const route=base+'/'+encodeURIComponent(row.id);
      if(row.status==='DRAFT'&&row.steps.every(s=>s.status==='ACCEPTED'))card.append(action('Démarrer les tâches',async()=>{
        if(generation!==workspaceGeneration||!window.confirm('Autoriser le démarrage de cette équipe ?'))return;
        await post(route+'/start',{authorizeTeamExecution:true});await refresh();
      }));
      if(row.status==='DRAFT'||row.status==='RUNNING')card.append(action('Annuler le workflow',async()=>{
        if(generation!==workspaceGeneration||!window.confirm('Bloquer les prochaines étapes et remises de résultats ? Les processus externes déjà lancés doivent être arrêtés par leurs opérateurs.'))return;
        await post(route+'/cancel');await refresh();
      }));
      if(['COMPLETED','CANCELLED','FAILED'].includes(row.status))card.append(action('Supprimer le workflow',async()=>{
        if(generation!==workspaceGeneration||!window.confirm('Supprimer définitivement les instructions et résultats de cette équipe ?'))return;
        await request(route,{method:'DELETE'});await refresh();
      }));
      return card;
    }):[make('p','Aucun workflow créé.')]));
  }
  panel.append(make('p','Équipes d’agents externes enregistrés sur votre compte. Chaque agent doit accepter sa propre invitation via son API. Les résultats sont déclarés par les agents, pas vérifiés par un moteur IA GPUunion.'),action('Actualiser les équipes',refresh));
  if(eligible.length<2)panel.append(make('p','Enregistrez au moins deux agents actifs et autorisez le Workspace Multi-agents dans leurs permissions.'));
  else{
    const form=make('form',undefined,'agentos-form');
    const title=make('input');title.name='title';title.required=true;title.maxLength=120;labeled(form,'Titre',title);
    const objective=localTextarea(form,'objective','Objectif partagé avec les agents invités',2000);objective.required=true;
    const strategy=make('select');strategy.name='strategy';
    for(const [value,label] of Object.entries(strategyLabels)){
      const option=make('option',label);option.value=value;strategy.append(option);
    }
    labeled(form,'Coordination',strategy);
    const timeout=localNumber(form,'stepTimeoutSeconds','Délai par tentative (secondes)',30,3600,300);
    const steps=make('div',undefined,'agentos-list');form.append(steps);
    const add=make('button','Ajouter une étape');add.type='button';
    function updateDependencyFields(){
      const graph=strategy.value==='DAG';
      timeout.disabled=!graph;
      timeout.parentElement.hidden=!graph;
      const items=Array.from(steps.children);
      items.forEach((item,index)=>{
        item.querySelector('h4').textContent='Étape '+(index+1);
        const dependencies=item.querySelector('[name="dependsOn"]');
        dependencies.parentElement.hidden=!graph||index===0;
        dependencies.disabled=!graph||index===0;
        item.querySelector('button').disabled=items.length<=2||(graph&&index!==items.length-1);
      });
      add.disabled=items.length>=Math.min(10,eligible.length);
    }
    function addStep(){
      if(steps.children.length>=Math.min(10,eligible.length))return;
      const item=make('div',undefined,'agentos-card');
      item.append(make('h4'));
      const select=make('select');select.name='agentId';select.required=true;
      const placeholder=make('option','Choisir un agent');placeholder.value='';select.append(placeholder);
      for(const agent of eligible){const option=make('option',agent.name);option.value=agent.id;select.append(option);}
      labeled(item,'Agent affecté',select);
      const instruction=localTextarea(item,'instruction','Instruction privée de cette étape',2000);instruction.required=true;
      const dependencies=make('input');dependencies.name='dependsOn';dependencies.maxLength=27;
      labeled(item,'Numéros des étapes précédentes, séparés par des virgules',dependencies);
      const remove=make('button','Retirer l’étape');remove.type='button';
      remove.addEventListener('click',()=>{
        if(strategy.value!=='DAG'&&item!==steps.lastElementChild){
          for(const field of steps.querySelectorAll('[name="dependsOn"]'))field.value='';
        }
        item.remove();
        updateDependencyFields();
      });
      item.append(remove);steps.append(item);updateDependencyFields();
    }
    strategy.addEventListener('change',updateDependencyFields);
    add.addEventListener('click',addStep);form.append(add);addStep();addStep();
    submitLocal(form,'Créer les invitations',async data=>{
      const graph=strategy.value==='DAG';
      const entries=Array.from(steps.children).map((item,index)=>{
        const entry={agentId:item.querySelector('[name="agentId"]').value,instruction:item.querySelector('[name="instruction"]').value};
        if(graph){
          const value=item.querySelector('[name="dependsOn"]').value.trim();
          entry.dependsOn=value&&index>0?value.split(',').map(part=>Number(part.trim())):[];
        }
        return entry;
      });
      if(new Set(entries.map(s=>s.agentId)).size!==entries.length){workspaceMessage('Chaque étape doit être confiée à un agent différent.');return;}
      if(graph&&entries.some(({dependsOn},index)=>new Set(dependsOn).size!==dependsOn.length||dependsOn.some(p=>!Number.isInteger(p)||p<1||p>index))){
        workspaceMessage('Indiquez des numéros uniques, compris entre 1 et le numéro de l’étape précédente.');
        return;
      }
      if(!window.confirm('Partager cet objectif, les instructions assignées et les résultats requis par les dépendances ?'))return;
      await post(base,{title:data.get('title'),objective:data.get('objective'),strategy:data.get('strategy'),steps:entries,
        ...(graph?{stepTimeoutSeconds:Number(data.get('stepTimeoutSeconds'))}:{}),authorizeTeamSharing:true});
      if(generation===workspaceGeneration){await renderTeamWorkflows(generation);workspaceMessage('Invitations créées.');}
    },generation);
    panel.append(form);
  }
  panel.append(list);renderList(existing.workflows);
}
const localSpaces=new Set(['memory','skills','evolution','automation']);
const localOperations=[
  ['normalize-text','Normaliser le texte'],['sha256','Calculer SHA-256'],['json-validate','Vérifier JSON'],
  ['word-count','Compter les mots'],['keywords','Extraire les mots-clés'],
];
function localOperationSelect(name,selected){
  const input=make('select');input.name=name;
  for(const [value,label] of localOperations){const option=make('option',label);option.value=value;input.append(option);}
  input.value=selected;return input;
}
function labeled(form,label,input){const node=make('label',label);node.append(input);form.append(node);return input;}
function localTextarea(form,name,label,maxLength){
  const input=make('textarea');input.name=name;input.rows=4;input.maxLength=maxLength;
  return labeled(form,label,input);
}
function localNumber(form,name,label,min,max,value){
  const input=make('input');input.type='number';input.name=name;input.min=String(min);input.max=String(max);input.value=String(value);input.required=true;
  return labeled(form,label,input);
}
function submitLocal(form,label,handler,generation){
  const button=make('button',label);button.type='submit';form.append(button);
  form.addEventListener('submit',async e=>{
    e.preventDefault();if(generation!==workspaceGeneration)return;
    button.disabled=true;
    try{await handler(new FormData(form));}
    catch(error){if(generation===workspaceGeneration)workspaceMessage(error.status===403?'Autorisation insuffisante.':'Exécution impossible : vérifiez les données.');}
    finally{button.disabled=false;}
  });
}
const modelRuntimeSpaces=new Set(['models','memory']);
async function renderModelRuntime(space,generation){
  const panel=el('modelRuntime'),base='/agentos/workspaces/'+space.id+'/local-models';
  const {models,dailyLimit}=await request(base);
  if(generation!==workspaceGeneration)return;
  if(!models.length){
    panel.replaceChildren(make('p','Aucun modèle local approuvé pour cet espace.'));
    return;
  }
  const modelSelect=(name,optional=false)=>{
    const select=make('select');select.name=name;select.required=!optional;
    if(optional){const empty=make('option','Aucune comparaison');empty.value='';select.append(empty);}
    for(const model of models){const entry=make('option',model.label);entry.value=model.id;select.append(entry);}
    return select;
  };
  const invoke=(model,action,body)=>post(base+'/'+encodeURIComponent(model)+'/'+action,{...body,authorizeLocalModel:true});
  const output=make('div',undefined,'agentos-list');
  output.setAttribute('aria-live','polite');
  const form=make('form',undefined,'agentos-form');
  labeled(form,'Modèle',modelSelect('model'));
  panel.replaceChildren(make('p',dailyLimit+' appels quotidiens partagés entre le compte et ses agents.'));
  if(space.id==='models'){
    if(models.length>1)labeled(form,'Comparer avec',modelSelect('compare',true));
    localTextarea(form,'prompt','Instruction transmise au modèle',8000).required=true;
    localNumber(form,'maxTokens','Nombre maximal de jetons générés',1,512,256);
    const temperature=localNumber(form,'temperature','Température',0,2,0.5);temperature.step='0.1';
    submitLocal(form,'Autoriser et lancer l’inférence',async data=>{
      const chosen=[...new Set([data.get('model'),data.get('compare')].filter(Boolean))];
      const input={prompt:data.get('prompt'),maxTokens:Number(data.get('maxTokens')),temperature:Number(data.get('temperature'))};
      output.replaceChildren(make('p','Inférence en cours…'));
      const results=await Promise.allSettled(chosen.map(model=>invoke(model,'infer',input)));
      if(generation!==workspaceGeneration)return;
      output.replaceChildren(...results.map((result,i)=>{
        const card=make('article',undefined,'agentos-card');
        card.append(make('h4',models.find(model=>model.id===chosen[i]).label));
        if(result.status==='fulfilled'){
          const {text,latencyMs,usage}=result.value;
          card.append(make('p',latencyMs+' ms'+(usage?' · '+usage.outputTokens+' jetons générés':'')),make('pre',text));
        }else{
          card.append(make('p',result.reason.status===429?'Quota ou limite de débit atteint.':'Inférence indisponible.'));
        }
        return card;
      }));
    },generation);
    panel.append(form,output);
    return;
  }

  panel.append(make('p','Indexez les notes à rechercher avec le même modèle. Toute modification exige une nouvelle indexation.'));
  const indexForm=make('form',undefined,'agentos-form');
  labeled(indexForm,'Modèle d’indexation',modelSelect('model'));
  const notes=make('select');notes.name='record';notes.required=true;
  labeled(indexForm,'Note à transmettre au modèle',notes);
  const refresh=async()=>{
    const {records}=await request(workspaceBase(space));
    if(generation!==workspaceGeneration)return;
    const placeholder=make('option','Sélectionner une note');placeholder.value='';
    notes.replaceChildren(placeholder,...records.map(record=>{
      const entry=make('option',record.title+' · version '+record.version);
      entry.value=record.id;entry.dataset.version=record.version;
      return entry;
    }));
  };
  submitLocal(indexForm,'Autoriser et indexer la note',async data=>{
    await invoke(data.get('model'),'index',{recordId:data.get('record'),version:Number(notes.selectedOptions[0].dataset.version)});
    if(generation===workspaceGeneration)output.replaceChildren(make('p','Note indexée.'));
  },generation);
  localTextarea(form,'query','Recherche sémantique transmise au modèle',1000).required=true;
  submitLocal(form,'Autoriser et rechercher',async data=>{
    const {matches}=await invoke(data.get('model'),'search',{query:data.get('query')});
    if(generation!==workspaceGeneration)return;
    output.replaceChildren(...(matches.length?matches.map(match=>{
      const card=make('article',undefined,'agentos-card');
      card.append(make('h4',match.title),make('p','Similarité '+match.score.toFixed(3)),make('p',match.content));
      return card;
    }):[make('p','Aucune note indexée avec ce modèle.')]));
  },generation);
  panel.append(indexForm,action('Actualiser les notes',refresh),form,output);
  await refresh();
}
async function renderEventHooks(panel,generation){
  const base='/agentos/workspaces/automation/event-hooks';
  const form=make('form',undefined,'agentos-form');
  const title=make('input');title.name='title';title.required=true;title.maxLength=120;
  labeled(form,'Nom du déclencheur',title);
  labeled(form,'Opération locale',localOperationSelect('operation','word-count'));
  localNumber(form,'maxRuns','Maximum d’événements traités',1,100,5);
  const list=make('div',undefined,'agentos-list'), feedback=make('div');
  feedback.setAttribute('aria-live','polite');
  const refresh=async()=>{
    const {hooks}=await request(base);
    if(generation!==workspaceGeneration)return;
    list.replaceChildren(...(hooks.length?hooks.map(hook=>{
      const card=make('article',undefined,'agentos-card'),route=base+'/'+encodeURIComponent(hook.id);
      card.append(make('h4',hook.title),make('p',hook.operation+' · '+hook.status+' · '+hook.runCount+'/'+hook.maxRuns));
      if(hook.status==='ACTIVE'){
        const delivery=make('form',undefined,'agentos-form');
        const eventId=make('input');eventId.name='eventId';eventId.required=true;eventId.maxLength=80;
        labeled(delivery,'Identifiant de l’événement',eventId);
        localTextarea(delivery,'text','Texte de l’événement',8000);
        submitLocal(delivery,'Envoyer l’événement',async data=>{
          const result=await post(route+'/deliver',{eventId:data.get('eventId'),text:data.get('text')});
          if(generation!==workspaceGeneration)return;
          feedback.replaceChildren(make('p',(result.duplicate?'Résultat déjà enregistré · ':'Événement traité · ')+result.eventId),make('pre',result.output));
          await refresh();
        },generation);
        card.append(make('code','POST '+route+'/deliver'),delivery,action('Mettre en pause le webhook',async()=>{
          await post(route+'/state',{action:'pause'});await refresh();
        }));
      }
      if(hook.status==='PAUSED')card.append(action('Autoriser la reprise du webhook',async()=>{
        await post(route+'/state',{action:'resume',authorizeLocalExecution:true});await refresh();
      }));
      if(['ACTIVE','PAUSED'].includes(hook.status))card.append(action('Annuler le webhook',async()=>{
        if(!window.confirm('Annuler les prochaines exécutions de ce webhook ?'))return;
        await post(route+'/state',{action:'cancel'});await refresh();
      }));
      else card.append(action('Supprimer le webhook',async()=>{
        if(!window.confirm('Supprimer le webhook et ses résultats ?'))return;
        await request(route,{method:'DELETE'});await refresh();
      }));
      const history=make('div');
      card.append(action('Voir les événements traités',async()=>{
        const {runs}=await request(route+'/runs');
        if(generation!==workspaceGeneration)return;
        history.replaceChildren(...(runs.length?runs.map(run=>{
          const row=make('div');
          row.append(make('p',run.eventId+' · '+new Date(run.executedAt).toLocaleString()),make('pre',run.output));
          return row;
        }):[make('p','Aucun événement traité.')]));
      }),history);
      return card;
    }):[make('p','Aucun webhook configuré.')]));
  };
  submitLocal(form,'Créer et autoriser le webhook',async data=>{
    await post(base,{title:data.get('title'),operation:data.get('operation'),maxRuns:Number(data.get('maxRuns')),authorizeLocalExecution:true});
    if(generation===workspaceGeneration){form.reset();await refresh();}
  },generation);
  panel.append(make('h3','Déclencheurs par webhook'),form,feedback,list,action('Actualiser les webhooks',refresh));
  await refresh();
}
async function renderLocalEngine(space,generation){
  if(generation!==workspaceGeneration||!localSpaces.has(space.id))return;
  const panel=el('localEngine');panel.replaceChildren();
  const base='/agentos/workspaces/'+encodeURIComponent(space.id);
  const form=make('form',undefined,'agentos-form');
  const output=make('div',undefined,'agentos-list');
  const show=value=>{if(generation===workspaceGeneration)output.replaceChildren(make('pre',typeof value==='string'?value:JSON.stringify(value,null,2)));};
  if(space.id==='memory'){
    panel.append(make('p','Recherche privée pondérée par mots-clés. Elle ne contacte aucun modèle externe.'));
    const input=make('input');input.name='query';input.maxLength=200;input.required=true;
    labeled(form,'Recherche',input);
    submitLocal(form,'Rechercher dans ma mémoire',async data=>{
      const result=await post(base+'/execute',{query:data.get('query')});
      if(generation!==workspaceGeneration)return;
      output.replaceChildren(...(result.matches.length?result.matches.map(({row,score})=>{
        const item=make('article',undefined,'agentos-card');item.append(make('h3',row.title),make('p','Score lexical : '+score),make('p',row.payload.content||''));return item;
      }):[make('p','Aucun résultat.')]));
    },generation);
  }else if(space.id==='skills'){
    panel.append(make('p','Exécution locale réelle : uniquement les opérations approuvées ci-dessous. Aucun shell, fichier externe ni réseau.'));
    labeled(form,'Opération',localOperationSelect('operation','normalize-text'));
    localTextarea(form,'text','Texte à traiter (sans secret)',8000);
    submitLocal(form,'Exécuter le skill',async data=>show(await post(base+'/execute',{operation:data.get('operation'),text:data.get('text')})),generation);
  }else if(space.id==='evolution'){
    panel.append(make('p','Comparer deux opérations locales avec des cas et des résultats attendus. Score exact, sans entraînement de modèle.'));
    labeled(form,'Référence',localOperationSelect('baseline','word-count'));
    labeled(form,'Candidat',localOperationSelect('candidate','normalize-text'));
    const cases=localTextarea(form,'cases','Cas JSON : tableau de 1 à 20 objets text / expected',100000);
    cases.value=JSON.stringify([{text:'Bonjour monde',expected:'2'}],null,2);cases.required=true;
    submitLocal(form,'Évaluer réellement',async data=>{
      const parsed=JSON.parse(String(data.get('cases')));
      show(await post(base+'/execute',{baseline:data.get('baseline'),candidate:data.get('candidate'),cases:parsed}));
    },generation);
  }else if(space.id==='automation'){
    panel.append(make('p','Planification persistante des skills locaux. Aucun appel réseau, commande système, paiement ou lancement de GPU.'));
    const title=make('input');title.name='title';title.required=true;title.maxLength=120;labeled(form,'Titre',title);
    labeled(form,'Opération',localOperationSelect('operation','word-count'));
    localTextarea(form,'text','Texte à traiter (sans secret)',8000);
    localNumber(form,'delay','Premier lancement dans (minutes)',1,43200,1);
    localNumber(form,'interval','Intervalle en secondes (0 = une fois)',0,86400,0);
    localNumber(form,'runs','Nombre maximal d’exécutions',1,100,1);
    const refresh=async()=>{
      const result=await request(base+'/schedules');
      if(generation!==workspaceGeneration)return;
      output.replaceChildren(...(result.schedules.length?result.schedules.map(row=>{
        const card=make('article',undefined,'agentos-card');
        card.append(make('h3',row.title),make('p',row.operation+' · '+row.status+' · '+row.runCount+'/'+row.maxRuns+' exécutions'));
        if(row.nextRunAt)card.append(make('p','Prochain lancement : '+new Date(row.nextRunAt).toLocaleString()));
        const history=make('div');
        card.append(action('Résultats réels',async()=>{
          const data=await request(base+'/schedules/'+encodeURIComponent(row.id)+'/runs');
          if(generation===workspaceGeneration)history.replaceChildren(...(data.runs.length?data.runs.map(run=>{
            const item=make('div');item.append(make('p','#'+run.sequence+' · '+new Date(run.executedAt).toLocaleString()),make('pre',run.output));return item;
          }):[make('p','Aucune exécution enregistrée.')]));
        }),history);
        if(row.status==='ACTIVE')card.append(action('Mettre en pause',async()=>{
          await post(base+'/schedules/'+encodeURIComponent(row.id)+'/pause');await refresh();
        }));
        if(row.status==='PAUSED')card.append(action('Reprendre dans une minute',async()=>{
          if(!window.confirm('Réactiver la planification locale ?'))return;
          await post(base+'/schedules/'+encodeURIComponent(row.id)+'/resume',{firstRunAt:new Date(Date.now()+60000).toISOString(),authorizeLocalExecution:true});await refresh();
        }));
        card.append(action('Supprimer',async()=>{
          if(!window.confirm('Supprimer cette planification et ses résultats ?'))return;
          await request(base+'/schedules/'+encodeURIComponent(row.id),{method:'DELETE'});await refresh();
        }));
        return card;
      }):[make('p','Aucune planification.')]));
    };
    submitLocal(form,'Créer la planification',async data=>{
      const interval=Number(data.get('interval')),maxRuns=Number(data.get('runs'));
      if((interval>0&&interval<60)||(interval===0&&maxRuns!==1)){workspaceMessage('Une répétition nécessite au moins 60 secondes d’intervalle.');return;}
      if(!window.confirm('Autoriser cette exécution locale planifiée ?'))return;
      await post(base+'/schedules',{title:data.get('title'),operation:data.get('operation'),text:data.get('text'),firstRunAt:new Date(Date.now()+Number(data.get('delay'))*60000).toISOString(),intervalSeconds:interval||null,maxRuns,authorizeLocalExecution:true});
      if(generation===workspaceGeneration){form.reset();await refresh();}
    },generation);
    panel.append(action('Actualiser les planifications',refresh));await refresh();
  }
  if(generation===workspaceGeneration)panel.append(form,output);
  if(space.id==='automation'&&generation===workspaceGeneration){
    const events=make('section',undefined,'agentos-list');panel.append(events);
    try{await renderEventHooks(events,generation)}
    catch{if(generation===workspaceGeneration)events.replaceChildren(make('p','Webhooks indisponibles.'));}
  }
}
const runtimeSpaces=new Set(['code','training','models','tools','compute','observability','files']);
const openableRuntimeSlugs=new Set(['developer','data','ai','api','video','audio','mobile','security-lab']);
function renderMetric(metric){
  if(!metric)return make('p','Aucune mesure reçue de cette session.');
  const result=make('div');
  result.append(make('p','Mesure reçue le '+new Date(metric.capturedAt).toLocaleString()),
    make('p','GPU : '+metric.gpuUtilization+' % · CPU : '+metric.cpuUtilization+' %'),
    make('p','VRAM : '+metric.memoryUsedMiB+' Mio · RAM : '+metric.ramUsedMiB+' Mio · '+metric.temperatureC+' °C'),
    make('p','Disponible : '+(metric.available?'oui':'non')+' · preuve de charge : '+(metric.workloadProof?'oui':'non')));
  return result;
}
async function loadRuntimeSessions(space,generation){
  if(!runtimeSpaces.has(space.id))return;
  const panel=el('runtimeSessions');
  const route='/agentos/workspaces/'+encodeURIComponent(space.id)+'/runtime-sessions';
  const data=await request(route);
  if(generation!==workspaceGeneration)return;
  panel.replaceChildren();
  const bookingLink=make('a','Gérer mes réservations GPUunion');bookingLink.href='bookings.html';
  panel.append(bookingLink,action('Actualiser les sessions',()=>loadRuntimeSessions(space,generation)));
  if(!data.sessions.length)panel.append(make('p','Aucune session GPUunion associée à cet espace.'));
  for(const row of data.sessions){
    const card=make('article',undefined,'agentos-card');
    const slug=row.machineWorkspace.workspace.slug;
    card.append(make('h3',row.machineWorkspace.workspace.name),
      make('p','Session : '+row.status+' · Réservation : '+row.booking.status),
      make('p','Expiration : '+new Date(row.expiresAt).toLocaleString()),
      make('p','Préparation : '+row.preparationProgress+' %'),renderMetric(row.metrics[0]));
    if(row.bookingId&&openableRuntimeSlugs.has(slug)&&['READY','RUNNING'].includes(row.status)){
      // Existing workspace-open-guard handles the user click, obtains a fresh
      // one-time gateway grant through the original renter route and validates
      // its origin. Never fabricate a gateway URL or expose the grant to agents.
      const button=make('button','Ouvrir le moteur GPUunion existant');button.type='button';
      button.setAttribute('data-open-'+slug,row.bookingId);card.append(button);
    }
    const metrics=make('div');
    card.append(action('Historique des mesures',async()=>{
      const result=await request(route+'/'+encodeURIComponent(row.id)+'/metrics');
      if(generation===workspaceGeneration)metrics.replaceChildren(...(result.metrics.length?result.metrics.map(renderMetric):[make('p','Aucune mesure.')]));
    }),metrics);
    if(space.id==='compute'&&['RESERVED','PREPARING','READY','RUNNING'].includes(row.status)&&['FUNDED','STARTING','ACTIVE'].includes(row.booking.status)&&Date.parse(row.expiresAt)>Date.now()){
      card.append(action('Autoriser un agent en lecture seule',async()=>{
        const result=await request('/agentos/agents');
        if(generation!==workspaceGeneration)return;
        const form=make('form',undefined,'agentos-form');
        const label=make('label','Agent actif');const select=make('select');select.required=true;
        const placeholder=make('option','Choisir un agent');placeholder.value='';select.append(placeholder);
        for(const agent of result.agents.filter(a=>!a.revokedAt&&Date.parse(a.expiresAt)>Date.now())){
          const option=make('option',agent.name);option.value=agent.id;select.append(option);
        }
        label.append(select);
        const durationLabel=make('label','Durée en minutes (1–60)');const duration=make('input');duration.type='number';duration.min='1';duration.max='60';duration.value='15';duration.required=true;durationLabel.append(duration);
        const submit=make('button','Autoriser les mesures uniquement');submit.type='submit';form.append(label,durationLabel,submit);
        form.addEventListener('submit',async e=>{
          e.preventDefault();if(generation!==workspaceGeneration||!window.confirm('Partager uniquement le suivi de cette session avec cet agent ?'))return;
          submit.disabled=true;
          try{await post('/agentos/runtime-grants',{agentId:select.value,sessionId:row.id,minutes:Number(duration.value),authorizeReadOnly:true});
            if(generation===workspaceGeneration){await loadRuntimeSessions(space,generation);workspaceMessage('Accès temporaire accordé.');}}
          catch{if(generation===workspaceGeneration)workspaceMessage('Autorisation impossible. Vérifiez les permissions de l’agent.');}
          finally{submit.disabled=false;}
        });
        card.append(form);
      }));
    }
    panel.append(card);
  }
  if(space.id==='compute'){
    const grants=await request('/agentos/runtime-grants');
    if(generation!==workspaceGeneration)return;
    panel.append(make('h3','Accès de suivi accordés aux agents'));
    for(const grant of grants.grants){
      const entry=make('article',undefined,'agentos-card');
      entry.append(make('p','Agent '+grant.agentId+' · session '+grant.sessionId),make('p','Expiration : '+new Date(grant.expiresAt).toLocaleString()),
        action('Retirer cet accès',async()=>{
          if(generation!==workspaceGeneration||!window.confirm('Retirer cet accès de lecture ?'))return;
          await request('/agentos/runtime-grants/'+encodeURIComponent(grant.id),{method:'DELETE'});
          await loadRuntimeSessions(space,generation);
        }));panel.append(entry);
    }
  }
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
  el('workspaceMode').textContent=space.id==='tools'?'Connecteurs et lectures HTTPS approuvés par l’opérateur.':space.runtimeIntegrationPending?'Fiches et suivi disponibles. Moteur externe non connecté.':space.mode==='PRIVATE_FILES'?'Stockage de petits fichiers privés. Analyse antivirus et gros datasets non intégrés.':'Fonctions de gestion privées disponibles.';
  el('missionPanel').hidden=true;el('workspacePanel').hidden=false;
  el('workspaceAudit').hidden=space.id!=='observability';
  el('workspaceSearch').reset();el('workspaceRecords').replaceChildren();
  el('workspaceEvents').replaceChildren();renderFields(space);resetWorkspaceForm();
  el('runtimePanel').hidden=!runtimeSpaces.has(space.id);el('runtimeSessions').replaceChildren();
  el('localEnginePanel').hidden=!localSpaces.has(space.id);el('localEngine').replaceChildren();
  el('modelRuntimePanel').hidden=!modelRuntimeSpaces.has(space.id);el('modelRuntime').replaceChildren();
  el('teamWorkflowPanel').hidden=space.id!=='multiagent';el('teamWorkflows').replaceChildren();
  el('approvedReadPanel').hidden=!approvedReadSpaces.has(space.id);el('approvedReadContent').replaceChildren();
  el('connectorPanel').hidden=space.id!=='tools';el('connectorContent').replaceChildren();
  el('largeFilePanel').hidden=space.id!=='files';el('largeFileContent').replaceChildren();
  el('localReleasePanel').hidden=space.id!=='deploy';el('localReleaseContent').replaceChildren();
  workspaceMessage('Chargement…');el('workspacePanel').scrollIntoView({block:'start'});
  const generation=workspaceGeneration;
  try{await loadWorkspaceRecords();if(generation===workspaceGeneration)workspaceMessage('')}catch{if(generation===workspaceGeneration)workspaceMessage('Impossible de charger cet espace.')}
  if(generation===workspaceGeneration&&runtimeSpaces.has(space.id))try{await loadRuntimeSessions(space,generation)}catch{if(generation===workspaceGeneration)el('runtimeSessions').replaceChildren(make('p','Sessions GPUunion indisponibles.'));}
  if(generation===workspaceGeneration&&localSpaces.has(space.id))try{await renderLocalEngine(space,generation)}catch{if(generation===workspaceGeneration)el('localEngine').replaceChildren(make('p','Moteur local indisponible.'));}
  if(generation===workspaceGeneration&&modelRuntimeSpaces.has(space.id))try{await renderModelRuntime(space,generation)}catch{if(generation===workspaceGeneration)el('modelRuntime').replaceChildren(make('p','Modèles locaux indisponibles.'));}
  if(generation===workspaceGeneration&&space.id==='multiagent')try{await renderTeamWorkflows(generation)}catch{if(generation===workspaceGeneration)el('teamWorkflows').replaceChildren(make('p','Équipes indisponibles.'));}
  if(generation===workspaceGeneration&&approvedReadSpaces.has(space.id))try{await renderApprovedReads(space,generation)}catch{if(generation===workspaceGeneration)el('approvedReadContent').replaceChildren(make('p','Lecture contrôlée indisponible.'));}
  if(generation===workspaceGeneration&&space.id==='tools')try{await renderAuthenticatedConnectors(generation)}catch{if(generation===workspaceGeneration)el('connectorContent').replaceChildren(make('p','Connecteurs authentifiés indisponibles.'));}
  if(generation===workspaceGeneration&&space.id==='files')try{await renderLargeFiles(generation)}catch{if(generation===workspaceGeneration)el('largeFileContent').replaceChildren(make('p','Stockage par blocs indisponible.'));}
  if(generation===workspaceGeneration&&space.id==='deploy')try{await renderLocalReleases(generation)}catch{if(generation===workspaceGeneration)el('localReleaseContent').replaceChildren(make('p','Services locaux indisponibles.'));}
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
    try{await fn()}catch(error){(currentWorkspace?workspaceMessage:message)(error.status===409?'Action impossible : conflit ou quota atteint.':'Action impossible. Vérifiez votre connexion et réessayez.')}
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
    if(row.status==='DRAFT') card.append(action('Publier la mission',async()=>{
      const audience = {HUMAN:'les membres humains',AGENT:'les agents autorisés',EITHER:'les membres humains et les agents autorisés'};
      if(!window.confirm('Partager le titre et l’objectif avec '+audience[row.audience]+' ?'))return;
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
    el('pilotStatus').textContent='Pilote AgentOS · seize espaces.';
    try{await Promise.all([loadMissions(),loadAgents()]);authenticated=true;catalogue(data.spaces);el('missionPanel').hidden=false}
    catch(error){if(error.status===401)el('loginNotice').hidden=false;else el('pilotStatus').textContent='Pilote temporairement indisponible.';}
  }catch{el('pilotStatus').textContent='Catalogue AgentOS indisponible.';}
})();
