// Vérifie les traductions de l'interface GPUbnb (site web + GPUbnb Host).
// Lancer : node --test scripts/i18n/check-locales.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '../..');
const web = path.join(root, 'apps/web');
const localesDir = path.join(web, 'locales');
const placeholders = s => (s.match(/\{\d+\}/g) || []).sort().join(',');

function declaredLanguages() {
  const src = fs.readFileSync(path.join(web, 'i18n.js'), 'utf8');
  const block = /var LANGUAGES = (\[[\s\S]*?\]);/.exec(src);
  assert.ok(block, 'LANGUAGES introuvable dans i18n.js');
  return JSON.parse(JSON.stringify(vm.runInNewContext(block[1])));
}

test('chaque langue déclarée a un dictionnaire, et inversement', () => {
  const declared = declaredLanguages().map(l => l.code).filter(c => c !== 'fr').sort();
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).map(f => f.slice(0, -5)).sort();
  assert.deepEqual(files, declared);
  for (const l of declaredLanguages()) assert.match(l.dir, /^(ltr|rtl)$/);
  assert.deepEqual(declaredLanguages().filter(l => l.dir === 'rtl').map(l => l.code).sort(), ['ar', 'ur']);
});

test('toutes les langues couvrent les mêmes textes, avec les mêmes marqueurs', () => {
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'));
  const dicts = Object.fromEntries(files.map(f => [f, JSON.parse(fs.readFileSync(path.join(localesDir, f), 'utf8'))]));
  const reference = Object.keys(dicts['en.json']).sort();
  assert.ok(reference.length > 1000, 'dictionnaire anglais incomplet');
  for (const [file, dict] of Object.entries(dicts)) {
    assert.deepEqual(Object.keys(dict).sort(), reference, `${file} : clés différentes de en.json`);
    for (const [fr, value] of Object.entries(dict)) {
      assert.equal(typeof value, 'string', `${file} : ${fr}`);
      assert.ok(value.trim(), `${file} : traduction vide pour « ${fr} »`);
      // Les marqueurs de pluriel français ({1}= "s") sont volontairement retirés de certaines traductions.
      const missing = placeholders(value).split(',').filter(p => p && !placeholders(fr).split(',').includes(p));
      assert.deepEqual(missing, [], `${file} : marqueur inconnu dans « ${value} »`);
    }
  }
});

test('chaque page web charge le sélecteur de langue en premier', () => {
  for (const f of fs.readdirSync(web).filter(f => f.endsWith('.html'))) {
    const html = fs.readFileSync(path.join(web, f), 'utf8');
    const i = html.indexOf('<script src="i18n.js"></script>');
    assert.ok(i > 0, `${f} ne charge pas i18n.js`);
    const firstScript = html.indexOf('<script');
    assert.equal(firstScript, i, `${f} : i18n.js doit être le premier script`);
  }
});

test('le profil accepte exactement les langues de l’interface', () => {
  const server = fs.readFileSync(path.join(root, 'apps/api/src/server.ts'), 'utf8');
  const m = /language:z\.enum\(\[([^\]]+)\]\)/.exec(server);
  assert.ok(m);
  const api = m[1].split(',').map(s => s.trim().replace(/'/g, '')).sort();
  assert.deepEqual(api, declaredLanguages().map(l => l.code).sort());
  const onboarding = fs.readFileSync(path.join(web, 'onboarding.html'), 'utf8');
  const options = [...onboarding.matchAll(/<option value="([a-z]{2})">/g)].map(x => x[1]).sort();
  assert.deepEqual(options, api);
});
