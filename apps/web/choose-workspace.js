'use strict';
const API=(window.GPUBNB_API_URL||'').replace(/\/$/,'');
const ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
const listingId=new URLSearchParams(location.search).get('listing');
const choices=document.querySelector('#workspaceChoices');
const status=document.querySelector('#workspaceStatus');
function encode58(bytes){if(!bytes.length)return '';const digits=[0];for(const byte of bytes){let carry=byte;for(let j=0;j<digits.length;j++){carry+=digits[j]<<8;digits[j]=carry%58;carry=(carry/58)|0}while(carry){digits.push(carry%58);carry=(carry/58)|0}}let out='';for(let k=0;k<bytes.length&&bytes[k]===0;k++)out+='1';for(let q=digits.length-1;q>=0;q--)out+=ALPHABET[digits[q]];return out}
async function request(path,options={}){const response=await fetch(`${API}${path}`,{credentials:'include',...options,headers:{accept:'application/json',...(options.body!==undefined?{'content-type':'application/json'}:{}),...(options.headers||{})}});const data=await response.json().catch(()=>({}));if(!response.ok)throw Object.assign(new Error(data.error||`HTTP ${response.status}`),{code:data.error,status:response.status});return data}
async function authenticate(){try{return await request('/auth/me')}catch(error){if(error.status!==401)throw error}const phantom=window.solana;if(!phantom?.isPhantom)throw new Error('Connectez-vous à GPUbnb ou installez Phantom pour continuer.');await phantom.connect();const wallet=phantom.publicKey.toString();const nonce=await request('/auth/nonce',{method:'POST',body:JSON.stringify({wallet})});const signed=await phantom.signMessage(new TextEncoder().encode(nonce.message),'utf8');await request('/auth/verify',{method:'POST',body:JSON.stringify({wallet,message:nonce.message,signature:encode58(signed.signature)})});return request('/auth/me')}
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const trialMaximum=listing=>Number.isInteger(listing.freeComputeBeta)&&listing.freeComputeBeta>=5&&listing.freeComputeBeta<=30?listing.freeComputeBeta:null;
function rentalMessage(message,link=false){
  status.textContent=message;
  if(link){
    const linkNode=document.createElement('a');
    linkNode.href='bookings.html';
    linkNode.textContent=' Mes réservations';
    status.append(linkNode);
  }
  status.focus();
}
async function prepareSelected(listing,workspace,button){
  if(button.disabled)return;
  button.disabled=true;
  button.textContent='Création automatique…';
  let booking=null;
  let attemptSent=false;
  const trial=trialMaximum(listing);
  const maximum=trial??1440;
  try{
    if(workspace.slug!=='compute')throw new Error('Ce workspace n’est pas activé dans la bêta.');
    await authenticate();
    const requested=prompt(`Durée de ${workspace.name}, en minutes (5 à ${maximum})${trial?' · 0 SOL, aucun dépôt · diagnostic CUDA : 10 min de calcul max, pas d’espace de travail':''} :`,trial?String(maximum):'60');
    if(requested===null){
      button.disabled=false;
      button.textContent=trial?'Réserver en test · 0 SOL':'Choisir cet espace';
      return;
    }
    const minutes=Number(requested.trim());
    if(!Number.isInteger(minutes)||minutes<5||minutes>maximum)throw new Error(`Choisissez une durée entre 5 et ${maximum} minutes.`);
    const startsAt=new Date(Date.now()+60_000);
    const endsAt=new Date(startsAt.getTime()+minutes*60_000);
    attemptSent=true;
    booking=await request('/bookings',{method:'POST',body:JSON.stringify({listingId:listing.id,startsAt:startsAt.toISOString(),endsAt:endsAt.toISOString(),idempotencyKey:crypto.randomUUID(),admissionProfile:trial?'EXPERIMENTAL':'OPEN',...(trial?{freeComputeBeta:true}:{})})});
    if(!booking?.id)throw new Error('Réponse de réservation incomplète.');
    if(trial&&booking.quotedLamports!=='0'&&booking.quotedLamports!==0)throw new Error('Le serveur n’a pas confirmé le tarif de 0 SOL. Aucun paiement lancé.');
    for(let attempt=0;attempt<40;attempt++){
      try{
        await request(`/bookings/${booking.id}/workspace-sessions`,{method:'POST',body:JSON.stringify({workspaceSlug:'compute'})});
        location.href='bookings.html';
        return;
      }catch(error){if(error.code!=='funded_booking_required')throw error}
      await wait(3000);
    }
    throw new Error('La préparation de l’essai prend plus de temps que prévu.');
  }catch(error){
    if(booking?.id){
      button.textContent='Réservation déjà créée';
      rentalMessage(`La réservation existe, mais la préparation n’a pas abouti : ${error.message}. Ne réservez pas à nouveau.`,true);
    }else if(attemptSent&&(!error.status||error.status>=500)){
      button.textContent='Vérifier mes réservations';
      rentalMessage(`Réservation non confirmée : ${error.message}. Vérifiez vos réservations avant de réessayer.`,true);
    }else{
      button.disabled=false;
      button.textContent='Réessayer';
      const text=error.code==='admission_denied'
        ?(trial?'Essai gratuit non admis : qualification Compute de ce GPU ou de son image requise. Aucune réservation créée.':'Réservation refusée par le profil Open pour ce GPU. Aucune réservation créée.')
        :error.code==='free_compute_beta_required'
          ?'Cette annonce est réservée au parcours d’essai gratuit. Rechargez la page.'
          :`Impossible de préparer automatiquement : ${error.message}`;
      rentalMessage(text);
    }
  }
}
function renderWorkspace(listing,workspace){const card=document.createElement('article');card.className='card';const compatibility=workspace.compatibility;card.innerHTML=`<span class="eyebrow">${workspace.icon} ${workspace.release}</span><h3>${workspace.name}</h3><p>${workspace.summary}</p><div class="meta"><span>Compatibilité ${compatibility.score} %</span><span>${workspace.technologies.join(' · ')}</span></div>`;const button=document.createElement('button');button.type='button';button.className='button button-primary';button.textContent=trialMaximum(listing)?'Réserver en test · 0 SOL':'Choisir cet espace';button.addEventListener('click',()=>prepareSelected(listing,workspace,button));card.append(button);if(listing.freeRentalRequests===true){const free=document.createElement('a');free.className='button button-secondary';free.href=`free-rental.html?listing=${encodeURIComponent(listing.id)}`;free.textContent='Demander gratuitement · 0 SOL';card.append(free)}return card}
const executableRequest=listingId?request(`/rental/listings/${encodeURIComponent(listingId)}/workspaces`):null;
(async()=>{if(!listingId){status.textContent='Aucun GPU sélectionné.';return}try{const listing=await executableRequest;document.querySelector('#selectedGpu').textContent=`${listing.title} · ${listing.gpu.vendor?`${listing.gpu.vendor} `:''}${listing.gpu.model} · ${listing.gpu.vramMiB} MiB VRAM`;const compatible=listing.workspaces.filter(workspace=>workspace.compatible&&workspace.slug==='compute');choices.replaceChildren(...compatible.map(workspace=>renderWorkspace(listing,workspace)));status.textContent=compatible.length?`${compatible.length} espace compatible. ${trialMaximum(listing)?'Essai à 0 SOL sans dépôt, sous réserve d’admission. ':''}GPUbnb préparera automatiquement le GPU Proof Compute.`:'Aucun espace Compute exécutable n’est compatible avec ce GPU.'}catch(error){status.textContent=`Impossible de charger les espaces : ${error.message}`}})();

// Catalogue complet des 13 Workspaces pour ce GPU précis : chaque carte reflète
// un état de compatibilité réel (calculé côté serveur par le même moteur que
// la réservation), jamais une disponibilité fictive. Seuls les Workspaces
// "réservable" ci-dessous mènent à une réservation réelle ; les autres
// restent au stade catalogue tant qu'aucun runtime exécutable ne les couvre.
const catalogueList=document.querySelector('#workspaceCatalogue');
const catalogueStatus=document.querySelector('#workspaceCatalogueStatus');
const CATALOGUE_STATE_LABEL={READY:'Compatible',LIMITED:'Compatible (mode limité)',INSTALL_REQUIRED:'Compatible — installation requise',INCOMPATIBLE:'Non compatible'};
function canExploreWorkspace(workspace,gpuMib){
  const minimum=workspace.minimum?.vramMiB??0;
  return Boolean(workspace.minimum)&&Number.isFinite(gpuMib)&&gpuMib>0
    &&Number.isFinite(minimum)&&minimum>=0&&minimum<=Math.min(4096,gpuMib);
}
function catalogueNode(tag,value,className){
  const node=document.createElement(tag);
  if(className)node.className=className;
  if(value!==undefined)node.textContent=value;
  return node;
}
function renderCatalogueCard(workspace,gpuMib,canReserve){
  const explore=canExploreWorkspace(workspace,gpuMib);
  const card=catalogueNode(explore?'details':'article',undefined,'card catalogue-card');
  const title=catalogueNode(explore?'summary':'h3',`${workspace.icon} ${workspace.name}${explore?' · Voir les détails':''}`,'eyebrow');
  const label=canReserve?'Parcours de réservation actif'
    :workspace.release!=='BETA'?'Non ouvert dans la bêta'
    :workspace.bookable?'Réservation non activée depuis cette page':'Non réservable sur ce GPU';
  title.append(catalogueNode('span',label,`catalogue-badge ${canReserve?'bookable':'upcoming'}`));
  card.append(title);
  card.append(catalogueNode('p',CATALOGUE_STATE_LABEL[workspace.compatibility.state]||'À analyser','meta'),
    catalogueNode('p',workspace.summary),
    catalogueNode('p',Number.isFinite(workspace.minimum?.vramMiB)
      ?`VRAM minimale : ${(workspace.minimum.vramMiB/1024).toLocaleString('fr-FR')} Go.`
      :workspace.minimum?'Aucun minimum de VRAM indiqué.':'Minimum de VRAM inconnu.','meta'));
  if(workspace.compatibility.missing.length){
    const missing=catalogueNode('ul',undefined,'catalogue-missing');
    missing.append(...workspace.compatibility.missing.map(item=>catalogueNode('li',item)));
    card.append(missing);
  }
  return card;
}
(async()=>{
  if(!listingId)return;
  try{
    const catalogue=await request(`/rental/listings/${encodeURIComponent(listingId)}/workspace-catalogue`);
    const gpuMib=catalogue.gpu?.vramMiB;
    const reservable=new Set((await executableRequest.catch(()=>null))?.workspaces
      ?.filter(workspace=>workspace.compatible&&workspace.slug==='compute').map(workspace=>workspace.slug)||[]);
    catalogueList.replaceChildren(...catalogue.workspaces.map(workspace=>
      renderCatalogueCard(workspace,gpuMib,reservable.has(workspace.slug))));
    const count=catalogue.workspaces.filter(workspace=>canExploreWorkspace(workspace,gpuMib)).length;
    catalogueStatus.textContent=`${count} espace(s) à explorer sur ${catalogue.workspaces.length} (jusqu’à 4 Go de VRAM). ${reservable.size} parcours de réservation actif(s), sous réserve d’admission.`;
  }catch(error){catalogueStatus.textContent=`Impossible de charger le catalogue complet : ${error.message}`;}
})();
