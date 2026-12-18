// Extrait les textes français visibles de l'interface (HTML, JS du site, JS transpilé de GPUbnb Host)
// pour les traduire dans apps/web/locales/<code>.json (clé = texte français exact, {0}… = valeur dynamique).
// Usage : node scripts/i18n/extract-strings.mjs <dossier> <sortie.json>
// Dépendances de développement (non livrées) : parse5, acorn, acorn-walk (licences MIT/BSD-2-Clause).
// Pour apps/host-desktop/src/*.ts, transpiler d'abord en JS (typescript.transpileModule) dans un dossier temporaire.
import fs from 'node:fs'; import path from 'node:path';
import { createRequire } from 'node:module';
const require = createRequire(process.env.I18N_TOOLS_NODE_MODULES ? process.env.I18N_TOOLS_NODE_MODULES + '/' : import.meta.url);
const parse5 = require('parse5'); const acorn = require('acorn'); const walk = require('acorn-walk');
const dir = process.argv[2];
const ATTRS = new Set(['placeholder','title','aria-label','alt','content','label']);
const out = new Map();
const norm = s => s.replace(/\s+/g,' ').trim();
const isText = s => /[A-Za-zÀ-ÿ]{2,}/.test(s) && (/[\sÀ-ÿ’']/.test(s) || /^[A-ZÀ-Ý][a-zà-ÿ]+$/.test(s)) && !/^(https?:|\/|\.|#|[a-z][a-zA-Z0-9]*\(|[.#\[][\w-])/.test(s)  && !/[{};]\s*$/.test(s) && !/^[\w-]+(\.[\w-]+)+$/.test(s);
function add(s, src){ s = norm(s); if(!s || !isText(s)) return; if(!out.has(s)) out.set(s, new Set()); out.get(s).add(src); }
function walkHtml(node, src){
  if(node.nodeName==='#text'){ add(node.value, src); return; }
  if(node.nodeName==='script'||node.nodeName==='style') return;
  if(node.attrs) for(const a of node.attrs){ if(ATTRS.has(a.name)){ if(a.name==='content'){ const n=node.attrs.find(x=>x.name==='name'||x.name==='property'); if(!n||!/description|title/.test(n.value)) continue;} add(a.value, src);} if(a.name==='value' && node.attrs.some(x=>x.name==='type'&&/submit|button/.test(x.value))) add(a.value,src); }
  for(const c of node.childNodes||[]) walkHtml(c, src);
  if(node.content) walkHtml(node.content, src);
}
function fromMarkup(str, src){
  if(/<[a-z!\/]/i.test(str)){ const frag = parse5.parseFragment(str); walkHtml(frag, src); }
  else add(str, src);
}
for(const f of fs.readdirSync(dir)){
  const p = path.join(dir,f);
  if(f.endsWith('.html')) walkHtml(parse5.parse(fs.readFileSync(p,'utf8')), f);
  else if(f.endsWith('.js') && !f.endsWith('.test.js') && f!=='config.js' && !f.startsWith('auth-config') && f!=='i18n.js'){
    const ast = acorn.parse(fs.readFileSync(p,'utf8'), {ecmaVersion:'latest', sourceType:'module', allowHashBang:true});
    walk.full(ast, n => {
      if(n.type==='Literal' && typeof n.value==='string') fromMarkup(n.value, f);

      if(n.type==='BinaryExpression'&&n.operator==='+'){
        const parts=[];const flat=x=>{if(x.type==='BinaryExpression'&&x.operator==='+'){flat(x.left);flat(x.right);}else parts.push(x);};flat(n);
        if(parts.some(x=>x.type==='Literal'&&typeof x.value==='string')){let s='',i=0;for(const x of parts){if(x.type==='Literal'&&typeof x.value==='string')s+=x.value;else if(x.type==='TemplateLiteral'&&!x.expressions.length)s+=x.quasis[0].value.cooked;else s+=`{${i++}}`;}if(i>0)fromMarkup(s,f);}
      }
      if(n.type==='TemplateLiteral'){ let s=''; n.quasis.forEach((q,i)=>{ s+=q.value.cooked; if(i<n.expressions.length) s+=`{${i}}`; }); fromMarkup(s, f); }
    });
  }
}
const res = [...out.keys()].sort();
fs.writeFileSync(process.argv[3], JSON.stringify(res, null, 1));
console.log(res.length);
