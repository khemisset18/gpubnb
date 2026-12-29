'use strict';
const cfg=window.GPUBNB_AUTH_CONFIG||{};
const API=(window.GPUBNB_CONFIG?.apiBase||window.GPUBNB_API_URL||'').replace(/\/$/,'');
const statusEl=document.querySelector('#status');
const configHelp=document.querySelector('#config-help');
const ALPHABET='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
function encode58(bytes){if(!bytes.length)return '';const digits=[0];for(const byte of bytes){let carry=byte;for(let j=0;j<digits.length;j++){carry+=digits[j]<<8;digits[j]=carry%58;carry=(carry/58)|0}while(carry){digits.push(carry%58);carry=(carry/58)|0}}let out='';for(let k=0;k<bytes.length&&bytes[k]===0;k++)out+='1';for(let q=digits.length-1;q>=0;q--)out+=ALPHABET[digits[q]];return out}
const setStatus=(m,e=false)=>{statusEl.textContent=m;statusEl.style.color=e?'#ff8b8b':'#73ffb7'};
async function api(path,options={}){const r=await fetch(`${API}${path}`,{credentials:'include',headers:{'content-type':'application/json',...(options.headers||{})},...options});const data=await r.json().catch(()=>({}));if(!r.ok){const error=new Error(data.error||`Erreur API (${r.status})`);error.code=data.error||null;error.status=r.status;throw error}return data;}
function configured(){return Boolean(cfg.supabaseUrl&&cfg.supabaseAnonKey&&!cfg.supabaseUrl.includes('YOUR_PROJECT')&&!cfg.supabaseAnonKey.includes('YOUR_PUBLIC'));}
let sharedSupabaseClient;
function supabaseClient(){if(!configured()){configHelp.hidden=false;throw new Error('Connexion Google/e-mail non configurée : complétez auth-config.js');}if(!window.supabase?.createClient)throw new Error('Le module Supabase n’a pas pu être chargé');sharedSupabaseClient ||= window.supabase.createClient(cfg.supabaseUrl,cfg.supabaseAnonKey,{auth:{persistSession:true,autoRefreshToken:true,detectSessionInUrl:true}});return sharedSupabaseClient}
function safeNext(){
 const next=new URLSearchParams(location.search).get('next')||'dashboard.html';
 const routes=new Set(['dashboard.html','host-install.html','machines.html','listings.html','publish.html','bookings.html','revenues.html','workspaces.html','index.html','free-rental.html']);
 const normalized=next.endsWith('.html')?next:`${next}.html`;
 // Only this page keeps a parameter: the listing the visitor was asking for.
 if(/^free-rental\.html\?listing=[a-z0-9]{8,40}$/.test(next))return next;
 return routes.has(normalized)?normalized:'dashboard.html';
}
function destination(needsOnboarding=false){
 const next=safeNext();
 // A free rental needs no name, phone or country: the profile form can wait.
 if(next.startsWith('free-rental.html'))return next;
 if(needsOnboarding)return `onboarding.html?next=${encodeURIComponent(next)}`;
  return next;
}
function authRedirectUrl(){
 const url=new URL(cfg.redirectUrl||'/auth.html',location.origin);
 if(url.origin!==location.origin)url.href=`${location.origin}/auth.html`;
 url.searchParams.set('next',safeNext());
 return url.toString();
}
async function exchangeSupabase(client){const {data:{session},error}=await client.auth.getSession();if(error)throw error;if(!session)throw new Error('Session Supabase absente');try{return await api('/auth/supabase',{method:'POST',body:JSON.stringify({accessToken:session.access_token})})}catch(error){if(error?.code==='invalid_supabase_session'){await client.auth.signOut({scope:'local'}).catch(()=>{});throw new Error('Session Supabase expirée. Reconnecte-toi.')}if(error?.code==='rate_limited')throw new Error('Trop de tentatives. Attends 15 minutes avant de réessayer.');throw error}}
document.querySelector('#google').addEventListener('click',async()=>{try{const client=supabaseClient();setStatus('Redirection vers Google…');const {error}=await client.auth.signInWithOAuth({provider:'google',options:{redirectTo:authRedirectUrl()}});if(error)throw error}catch(e){setStatus(e.message||'Erreur Google',true)}});
document.querySelector('#phantom').addEventListener('click',async()=>{try{const wallet=window.phantom?.solana||window.solana;if(!wallet?.isPhantom)throw new Error('Phantom n’est pas installé');await wallet.connect();const publicKey=wallet.publicKey.toString();setStatus('Signature Phantom en cours…');const nonce=await api('/auth/nonce',{method:'POST',body:JSON.stringify({wallet:publicKey})});const signed=await wallet.signMessage(new TextEncoder().encode(nonce.message),'utf8');await api('/auth/verify',{method:'POST',body:JSON.stringify({wallet:publicKey,message:nonce.message,signature:encode58(signed.signature)})});location.href=destination(true);}catch(e){setStatus(e.message||'Erreur Phantom',true)}});
document.querySelector('#email-form').addEventListener('submit',async(e)=>{e.preventDefault();try{const client=supabaseClient();const email=document.querySelector('#email').value.trim();const password=document.querySelector('#password').value;const pseudonym=document.querySelector('#pseudonym').value.trim();setStatus('Connexion en cours…');let result=await client.auth.signInWithPassword({email,password});if(result.error){result=await client.auth.signUp({email,password,options:{data:{pseudonym},emailRedirectTo:authRedirectUrl()}});if(result.error)throw result.error;if(!result.data.session){setStatus('Compte créé. Ouvrez l’e-mail de confirmation avant de vous connecter.');return}}const exchanged=await exchangeSupabase(client);location.href=destination(exchanged.user.needsOnboarding);}catch(err){setStatus(err.message||'Erreur de connexion',true)}});
(async()=>{try{if(!configured()){configHelp.hidden=false;return;}const client=supabaseClient();const {data:{session}}=await client.auth.getSession();if(session){setStatus('Finalisation de la connexion…');const exchanged=await exchangeSupabase(client);location.href=destination(exchanged.user.needsOnboarding);}}catch(e){setStatus(e.message||'Impossible de finaliser la connexion',true)}})();
