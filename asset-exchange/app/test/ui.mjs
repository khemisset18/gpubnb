#!/usr/bin/env node
// Clicks through the real page in a headless browser, as two users, until a swap is settled and written in the history.
//   node ui.mjs <browser executable> <screenshots directory> [url A] [url B]
// Needs both agents with an account and linked: run e2e.mjs once before.
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [browser, shots, urlA = "http://127.0.0.1:7411", urlB = "http://127.0.0.1:7412"] = process.argv.slice(2);
const profile = mkdtempSync(join(tmpdir(), "gpubnb-ui-"));
mkdirSync(shots, { recursive: true });
const sleep = (ms) => new Promise((r) => { setTimeout(r, ms); });
const child = spawn(browser, ["--headless=new", "--remote-debugging-port=9333", `--user-data-dir=${profile}`, "--no-first-run", "--lang=fr-FR", "--disable-gpu", "about:blank"], { stdio: "ignore" });
const started = Date.now();
const problems = [];

async function page(url, width = 1280, height = 900) {
  let info;
  for (let i = 0; !info; i += 1) {
    try { info = await (await fetch("http://127.0.0.1:9333/json/new?about:blank", { method: "PUT" })).json(); } catch (e) { if (i > 40) throw e; await sleep(250); }
  }
  const socket = new WebSocket(info.webSocketDebuggerUrl);
  await new Promise((r) => { socket.onopen = r; });
  let n = 0;
  const waiting = new Map();
  socket.onmessage = ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) { waiting.get(m.id)?.(m); waiting.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") problems.push(m.params.exceptionDetails.exception?.description ?? m.params.exceptionDetails.text);
    if (m.method === "Log.entryAdded" && m.params.entry.level === "error" && !/status of 409/.test(m.params.entry.text)) problems.push(`${m.params.entry.text} ${m.params.entry.url ?? ""}`);
  };
  const cdp = (method, params = {}) => new Promise((r) => { n += 1; waiting.set(n, r); socket.send(JSON.stringify({ id: n, method, params })); });
  await cdp("Runtime.enable"); await cdp("Log.enable"); await cdp("Page.enable");
  const size = (w, h) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 });
  await size(width, height);
  await cdp("Page.navigate", { url });
  const js = async (code) => {
    const r = await cdp("Runtime.evaluate", { expression: `(()=>{${code}})()`, returnByValue: true, awaitPromise: true });
    if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description);
    return r.result.result.value;
  };
  const until = async (what, code, seconds = 30) => {
    const end = Date.now() + seconds * 1000;
    for (;;) {
      const v = await js(code);
      if (v) return v;
      if (Date.now() > end) { await shot("echec"); throw new Error(`not on the page: ${what}`); }
      await sleep(400);
    }
  };
  // A real mouse click in the middle of the visible button carrying this text.
  const click = async (text, scope = "body") => {
    await cdp("Page.bringToFront"); // a hidden tab delivers its dialog events only when it is painted
    await sleep(400);
    const at = await until(`button "${text}"`, `const b=[...document.querySelectorAll(${JSON.stringify(scope)}+" button,"+${JSON.stringify(scope)}+" a")].find(x=>x.textContent.trim()===${JSON.stringify(text)}&&x.offsetParent&&!x.disabled);if(!b)return null;b.scrollIntoView({block:"center",behavior:"instant"});const r=b.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}`);
    for (const type of ["mousePressed", "mouseReleased"]) await cdp("Input.dispatchMouseEvent", { type, ...at, button: "left", clickCount: 1 });
    await sleep(300);
  };
  const type = async (id, text) => { await until(`field ${id}`, `return document.getElementById("${id}").offsetParent!==null`); await js(`document.getElementById("${id}").focus()`); await cdp("Input.insertText", { text }); };
  const choose = (id, value) => js(`const s=document.getElementById("${id}");s.value="${value}";s.dispatchEvent(new Event("input",{bubbles:true}))`);
  const shot = async (name) => writeFileSync(join(shots, `${name}.png`), Buffer.from((await cdp("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  const has = (text, seconds, scope = "main") => until(`"${text}"`, `return document.querySelector("${scope}").innerText.includes(${JSON.stringify(text)})`, seconds);
  return { js, until, click, type, choose, shot, has, size };
}

let code = 1;
try {
  const [a, b] = [await page(`${urlA}/exchange.html`), await page(`${urlB}/exchange.html`)];
  const password = "essai-sans-valeur-7"; // the one of e2e.mjs
  for (const u of [a, b]) {
    if (await u.until("wallet screen", 'const shown=(id)=>!document.getElementById(id).hidden;return shown("tabs")?"open":shown("view-locked")&&"locked"') === "locked") {
      await u.type("password", password); await u.click("Ouvrir"); await u.has("Carnet d'offres", 30);
    }
  }
  await a.has("Carnet d'offres");
  if (!await a.js('return document.querySelector(".ex-mode").innerText.includes("MODE TEST — FONDS SANS VALEUR")')) throw new Error("test banner missing");
  // The password screens, on the wallet of A.
  await a.click("Portefeuille"); await a.has("Verrouiller");
  await a.type("backup-password", "pas le bon mot"); await a.click("Afficher le code de sauvegarde"); await a.has("Mot de passe incorrect");
  await a.type("backup-password", password); await a.click("Afficher le code de sauvegarde");
  await a.until("backup code", 'return /^([0-9a-f]{6} ){11}[0-9a-f]{6}$/.test(document.querySelector("#dialog-body code")?.textContent??"")', 15);
  await a.click("Fermer", "dialog");
  if (await a.js('return document.querySelector("#dialog-body").innerHTML+document.querySelector("#backup-password").value')) problems.push("the code or the password stays in the page");
  await a.js('window.saved=null;URL.createObjectURL=(b)=>{b.text().then((t)=>{window.saved=t});return "data:,"}');
  await a.click("Télécharger le fichier");
  await a.until("backup file", 'return window.saved&&JSON.parse(window.saved).version===1', 15);
  await a.click("Verrouiller le portefeuille"); await a.has("Portefeuille verrouillé", 20); await a.shot("verrouille");
  await a.type("password", "pas le bon mot"); await a.click("Ouvrir"); await a.has("Mot de passe incorrect");
  await a.type("password", password); await a.click("Ouvrir"); await a.has("Portefeuille de test", 30);
  // A new user has nothing: the button of the wallet must really bring coins.
  for (const [u, name, enough] of [[a, "Litecoin", 1], [b, "Dogecoin", 300]]) {
    await u.click("Portefeuille"); await u.has(name, 40);
    const row = `[...document.querySelectorAll("#balances tr")].find(r=>r.innerText.includes("${name}"))`;
    const free = () => u.js(`return parseFloat(${row}.cells[1].innerText.replace(/\\s/g,"").replace(",","."))`);
    if (await free() < enough) {
      await u.js(`${row}.id="mine"`); await u.click("Recevoir des pièces de test", "#mine");
      await u.until("coins received", `return parseFloat(${row}.cells[1].innerText.replace(/\\s/g,"").replace(",","."))>=${enough}`, 60);
    }
  }
  await a.shot("portefeuille");
  // Coins sent to the address shown on the page of B.
  const target = (await (await fetch(`${urlB}/api/state`)).json()).balances.litecoin.receive;
  const before = await a.js('return document.querySelectorAll("#sent tbody tr").length');
  await a.choose("send-chain", "litecoin");
  await a.type("send-to", target.slice(0, -2)); await a.type("send-amount", "0,25"); await a.click("Vérifier", "#form-send"); await a.has("Adresse incorrecte");
  await a.type("send-to", target.slice(-2)); await a.click("Vérifier", "#form-send"); await a.has("ne peut pas être annulé", 10, "dialog");
  if (!await a.js(`const t=document.querySelector("dialog").innerText;return t.includes("0,25 LTC")&&t.includes("${target}")`)) problems.push("the confirmation does not show the payment");
  await a.type("send-password", "pas le bon mot"); await a.click("Envoyer", "dialog"); await a.has("Mot de passe incorrect");
  await a.click("Vérifier", "#form-send"); await a.has("ne peut pas être annulé", 10, "dialog"); await a.shot("envoyer");
  await a.type("send-password", password); await a.click("Envoyer", "dialog"); await a.has("Transmis au réseau", 20);
  await a.until("one more payment", `return document.querySelectorAll("#sent tbody tr").length===${before + 1}`, 15); await a.shot("envoye");
  // The answer of the next payment is lost on the way. The user presses the button again: the same payment, not another one.
  await a.until("change back", 'const r=[...document.querySelectorAll("#balances tr")].find(x=>x.innerText.includes("Litecoin"));return parseFloat(r.cells[1].innerText.replace(/\\s/g,"").replace(",","."))>=1', 60);
  await a.js('const f=window.fetch;window.fetch=async(...x)=>{const r=await f(...x);if(x[0]==="/api/send"&&!window.lost){window.lost=true;throw new TypeError("réponse perdue")}return r}');
  await a.choose("send-chain", "litecoin"); await a.js('document.getElementById("send-to").value="";document.getElementById("send-amount").value=""');
  await a.type("send-to", target); await a.type("send-amount", "0,25"); await a.click("Vérifier", "#form-send"); await a.has("Vous avez déjà envoyé ce montant", 10, "dialog"); await a.shot("deja-envoye");
  await a.type("send-password", password); await a.click("Envoyer", "dialog");
  await a.until("answer lost", "return window.lost===true&&localStorage.getItem('gpubnb-exchange-order')!==null", 20);
  await a.click("Vérifier", "#form-send"); await a.has("Le réseau confirme dans quelques minutes", 20, "body"); await a.shot("reponse-perdue");
  await sleep(3000);
  if (await a.js(`return document.querySelectorAll("#sent tbody tr").length!==${before + 2}||document.querySelector("dialog").open||localStorage.getItem('gpubnb-exchange-order')!==null`)) problems.push("a lost answer made another payment");
  // The change of that payment can be used again after its first block.
  await a.until("change confirmed", 'const r=[...document.querySelectorAll("#balances tr")].find(x=>x.innerText.includes("Litecoin"));return parseFloat(r.cells[1].innerText.replace(/\\s/g,"").replace(",","."))>=1', 60);
  await a.click("Réseaux"); await a.has("bloc"); await a.has("Gardien 1"); await a.shot("reseaux");
  // One pair stopped by hand, opened again with the password only.
  await a.click("Créer une offre"); await a.js('document.querySelector(".ex-pairs").open=true');
  const line = '[...document.querySelectorAll("#pairs li")].find(x=>/LTC \\/ DOGE|DOGE \\/ LTC/.test(x.innerText))';
  await a.until("the pair is open", `return ${line}?.innerText.includes("disponible")`, 60);
  await a.js(`${line}.id="pair"`); await a.click("Arrêter", "#pair"); await a.has("arrêtée par vous"); await a.shot("paire-arretee");
  for (const [typed, text] of [["pas le bon mot", "Mot de passe incorrect"], [password, "Rouvert"]]) {
    await a.js(`${line}.id="pair"`); await a.click("Rouvrir", "#pair"); await a.type("reopen-password", typed); await a.click("Rouvrir", "dialog"); await a.has(text, 20, "body");
  }
  await a.until("the pair is open again", `return ${line}.innerText.includes("disponible")`, 20);
  await a.click("Créer une offre");
  await a.choose("give", "litecoin"); await a.choose("want", "dogecoin");
  await a.type("give-amount", "0,5"); await a.type("want-amount", "250"); await a.shot("creer");
  await a.click("Vérifier et publier"); await a.has("Rien n'est déposé maintenant", 5, "dialog"); await a.shot("confirmer-offre");
  await a.click("Publier l'offre", "dialog"); await a.has("Offre publiée");
  await b.click("Carnet d'offres"); await b.click("Accepter", "#offers"); await b.has("Commission GPUunion", 5, "dialog"); await b.shot("accepter");
  await b.click("Accepter l'offre", "dialog"); await b.has("Rien n'est encore déposé");
  await a.click("Mes échanges1").catch(() => a.js('location.hash="echanges"')); await a.has("accepte votre offre"); await a.shot("demande");
  // What A receives goes on to another wallet: here the address of B, which is one like any other.
  const elsewhere = (await (await fetch(`${urlB}/api/state`)).json()).balances.dogecoin.receive;
  const confirm = async (address) => { await a.click("Confirmer l'échange"); await a.has("sur une autre adresse", 5, "dialog"); await a.type("payout", address); await a.shot("confirmer-echange"); await a.click("Confirmer et déposer", "dialog"); };
  await confirm(elsewhere.slice(0, -1)); await a.has("Adresse incorrecte");
  await confirm(elsewhere); await a.has("ne peut pas être annulé", 10, "dialog"); await a.shot("autre-adresse");
  await a.type("payout-password", "pas le bon mot"); await a.click("Utiliser cette adresse", "dialog"); await a.has("Mot de passe incorrect");
  await confirm(elsewhere); await a.has("ne peut pas être annulé", 10, "dialog");
  await a.type("payout-password", password); await a.click("Utiliser cette adresse", "dialog"); await a.has("Votre dépôt de 0,5 LTC");
  console.log(`${Math.round((Date.now() - started) / 1000)}s swap confirmed`);
  await b.has("Si l'autre personne disparaît", 60); await b.shot("en-cours");
  await b.has("suivi actif", 60); await b.shot("gardien");
  await b.size(390, 800); await sleep(500); await b.shot("telephone");
  if (await b.js("return document.documentElement.scrollWidth>innerWidth")) problems.push("the page is wider than a phone");
  await b.until("settled", 'return !document.querySelector("#running").children.length&&document.querySelector("#history").innerText.includes("Échange réussi")', 90);
  await a.until("settled", 'return !document.querySelector("#running").children.length', 30); await a.shot("historique");
  code = problems.length ? 1 : 0;
} catch (error) { problems.push(error.message); }
console.log(`${Math.round((Date.now() - started) / 1000)}s`, code ? "FAIL" : "PASS", problems);
child.kill();
await sleep(800);
try { rmSync(profile, { recursive: true, force: true, maxRetries: 5 }); } catch { /* the browser is still closing */ }
process.exit(code);
