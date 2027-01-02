import http from 'node:http'; import fs from 'node:fs'; import { spawn } from 'node:child_process';
const S='./essai', G='../../../workspaces/gaming-steam';
const html=`<body style="margin:0"><div id=fichiers style="position:fixed;top:0;right:0"></div><canvas width=800 height=600 style="background:#345"></canvas><script type=module>
import { Receiver, offer } from './files.js'; window.dit=[];
const save=(n,b)=>offer(document.querySelector('#fichiers'),n,b);
const r=new Receiver({answer(){},save,tell:t=>dit.push(t)}), e=new TextEncoder();
const p=(k,d)=>{const b=new Uint8Array(5+d.length);new DataView(b.buffer).setUint32(0,d.length+1);b[4]=k.charCodeAt(0);b.set(d,5);r.push(b)};
window.recoit=n=>{p('f',e.encode(JSON.stringify({name:n,size:2456})));p('d',new Uint8Array(2456));p('e',new Uint8Array())}; window.pret=1;</script>`;
const srv=http.createServer((q,a)=>{const f=q.url.slice(1); if(f.endsWith('.js')){a.setHeader('content-type','text/javascript');a.end(fs.readFileSync(G+'/'+f));}else{a.setHeader('content-type','text/html');a.end(html);}}).listen(0,'127.0.0.1');
await new Promise(r=>srv.on('listening',r)); const url='http://127.0.0.1:'+srv.address().port+'/'; const wait=m=>new Promise(r=>setTimeout(r,m));
async function cas(nom,port,prefs){ const u=S+'/p-'+nom,d=S+'/d-'+nom; for(const x of[u,d])fs.rmSync(x,{recursive:true,force:true}); fs.mkdirSync(u+'/Default',{recursive:true}); fs.mkdirSync(d);
 fs.writeFileSync(u+'/Default/Preferences',JSON.stringify({download:{default_directory:d.replaceAll('/','\\'),prompt_for_download:false},...prefs}));
 const c=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--no-first-run','--remote-debugging-port='+port,'--user-data-dir='+u,url],{stdio:'ignore'});
 try{ let t; for(let i=0;i<40&&!t;i++){await wait(500); t=await fetch(`http://127.0.0.1:${port}/json/list`).then(r=>r.json()).then(l=>l.find(x=>x.type==='page')).catch(()=>0);}
 const w=new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>w.onopen=r); let n=0; const at={}; w.onmessage=m=>{const o=JSON.parse(m.data); at[o.id]?.(o.result)}; const ask=(method,params={})=>new Promise(r=>{at[++n]=r;w.send(JSON.stringify({id:n,method,params}))});
 const js=x=>ask('Runtime.evaluate',{expression:x,returnByValue:true}).then(r=>r.result?.value); await wait(1500);
 const clicLien=async i=>{const {x,y}=JSON.parse(await js(`(()=>{const r=document.querySelectorAll('#fichiers a')[${i}].getBoundingClientRect();return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2})})()`)); for(const type of['mousePressed','mouseReleased'])await ask('Input.dispatchMouseEvent',{type,x,y,button:'left',clickCount:1})};
 const dits=()=>js("[...document.querySelectorAll('#fichiers p')].map(p=>p.textContent)");
 console.log(nom,'vraie fenetre disponible:',await js('typeof showSaveFilePicker'));
 await js("recoit('a.xcf')"); await js(`window.vrai=showSaveFilePicker; window.showSaveFilePicker=async o=>{window.actif=navigator.userActivation.isActive;return (await navigator.storage.getDirectory()).getFileHandle(o.suggestedName,{create:true})};1`);
 await wait(8000); await clicLien(0); await wait(1000);
 const ecrit=(await ask('Runtime.evaluate',{expression:"(async()=>(await(await(await navigator.storage.getDirectory()).getFileHandle('a.xcf')).getFile()).size)()",awaitPromise:true,returnByValue:true})).result.value;
 console.log(nom,'ecrit:',ecrit,'geste:',await js('actif'),await dits());
 await js("window.showSaveFilePicker=async()=>{throw new DOMException('x','AbortError')};1"); await clicLien(0); await wait(300); console.log(nom,'annule:',await dits());
 await js("window.showSaveFilePicker=async()=>({name:'a',createWritable:async()=>{throw new Error('plein')}});1"); await clicLien(0); await wait(300); console.log(nom,'disque plein:',await dits());
 await js("window.showSaveFilePicker=async()=>{throw new DOMException('x','SecurityError')};1"); await clicLien(0); await wait(1500); console.log(nom,'refuse -> secours:',await dits(),fs.readdirSync(d)); }
 finally{c.kill();} }
await Promise.all([cas('normal',9441,{}),cas('bloque',9442,{profile:{default_content_setting_values:{automatic_downloads:2}}})]); srv.close(); process.exit(0);
