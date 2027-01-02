/*
 * GPUunion — sélecteur de langue et traduction de l'interface.
 *
 * Le français reste la langue source : chaque page est écrite en français et
 * ce script remplace, dans le DOM, les textes et attributs visibles par leur
 * traduction lue dans locales/<code>.json (clé = texte français exact).
 * Les textes ajoutés plus tard par les scripts de page sont traduits au vol
 * grâce à un MutationObserver. Les textes contenant des valeurs dynamiques sont
 * décrits avec des marqueurs {0}, {1}… et reconnus par motif.
 *
 * Aucun service tiers : pas de CDN, pas de traduction automatique en ligne.
 * Utilisé tel quel par le site (balise <script defer src="i18n.js">) et par
 * l'application GPUunion Host (import module + GPUBNB_I18N.init({ loader })).
 */
(function () {
  'use strict';

  var STORAGE_KEY = 'gpubnb.lang';
  var SOURCE = 'fr';
  // Ordre d'affichage du sélecteur. `dir` pilote le sens d'écriture.
  var LANGUAGES = [
    { code: 'fr', name: 'Français', dir: 'ltr' },
    { code: 'en', name: 'English', dir: 'ltr' },
    { code: 'ru', name: 'Русский', dir: 'ltr' },
    { code: 'zh', name: '中文（简体）', dir: 'ltr', htmlLang: 'zh-Hans' },
    { code: 'ko', name: '한국어', dir: 'ltr' },
    { code: 'hi', name: 'हिन्दी', dir: 'ltr' },
    { code: 'ar', name: 'العربية', dir: 'rtl' },
    { code: 'ur', name: 'اردو', dir: 'rtl' },
    { code: 'de', name: 'Deutsch', dir: 'ltr' },
    { code: 'ja', name: '日本語', dir: 'ltr' },
    { code: 'fi', name: 'Suomi', dir: 'ltr' },
    { code: 'it', name: 'Italiano', dir: 'ltr' }
  ];
  var LABELS = {
    fr: 'Langue', en: 'Language', ru: 'Язык', zh: '语言', ko: '언어', hi: 'भाषा',
    ar: 'اللغة', ur: 'زبان', de: 'Sprache', ja: '言語', fi: 'Kieli', it: 'Lingua'
  };
  var TRANSLATED_ATTRIBUTES = ['placeholder', 'title', 'aria-label', 'alt', 'label'];
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, NOINDEX: 1, TEXTAREA: 1, CODE: 1, PRE: 1, KBD: 1, SAMP: 1 };

  var byCode = {};
  LANGUAGES.forEach(function (l) { byCode[l.code] = l; });

  var state = {
    lang: SOURCE,
    exact: null,      // Map texte normalisé -> traduction
    patterns: [],     // [{ re, template }]
    observer: null,
    started: false,
    loader: null,
    base: ''
  };

  function normalise(text) { return String(text).replace(/\s+/g, ' ').trim(); }

  function safeStorage(action, value) {
    try {
      if (action === 'get') return window.localStorage.getItem(STORAGE_KEY);
      window.localStorage.setItem(STORAGE_KEY, value);
    } catch (_) { /* stockage indisponible : on garde la langue de la session */ }
    return null;
  }

  function fromQuery() {
    try { return new URLSearchParams(window.location.search).get('lang'); } catch (_) { return null; }
  }

  function matchBrowserLanguage() {
    var prefs = (navigator.languages && navigator.languages.length) ? navigator.languages : [navigator.language || ''];
    for (var i = 0; i < prefs.length; i++) {
      var code = String(prefs[i] || '').toLowerCase().split('-')[0];
      if (byCode[code]) return code;
    }
    return SOURCE;
  }

  function resolveLanguage() {
    var q = fromQuery();
    if (q && byCode[q]) { safeStorage('set', q); return q; }
    var stored = safeStorage('get');
    if (stored && byCode[stored]) return stored;
    return matchBrowserLanguage();
  }

  function escapeRegExp(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

  function compile(dict) {
    var exact = new Map();
    var patterns = [];
    Object.keys(dict).forEach(function (key) {
      var value = dict[key];
      if (typeof value !== 'string' || !value) return;
      var k = normalise(key);
      exact.set(k, value);
      if (/\{\d+\}/.test(k)) {
        var order = [];
        var source = k.split(/(\{\d+\})/).map(function (part) {
          var m = /^\{(\d+)\}$/.exec(part);
          if (m) { order.push(m[1]); return '([\\s\\S]*?)'; }
          return escapeRegExp(part);
        }).join('');
        // Un motif composé uniquement de marqueurs reconnaîtrait n'importe quoi.
        if (normalise(k.replace(/\{\d+\}/g, '')).length < 2) return;
        patterns.push({ re: new RegExp('^' + source + '$'), order: order, template: value, weight: k.length });
      }
    });
    patterns.sort(function (a, b) { return b.weight - a.weight; });
    state.exact = exact;
    state.patterns = patterns;
  }

  function translateCore(key) {
    if (!state.exact || !key) return null;
    var hit = state.exact.get(key);
    if (hit !== undefined) return hit;
    for (var i = 0; i < state.patterns.length; i++) {
      var p = state.patterns[i];
      var m = p.re.exec(key);
      if (!m) continue;
      var values = {};
      p.order.forEach(function (name, idx) {
        var v = m[idx + 1];
        var inner = state.exact.get(normalise(v));
        values[name] = inner !== undefined ? inner : v;
      });
      return p.template.replace(/\{(\d+)\}/g, function (all, n) { return values[n] !== undefined ? values[n] : all; });
    }
    return null;
  }

  /** Traduit une chaîne (en conservant les espaces de bord). */
  function t(text) {
    if (text === null || text === undefined) return text;
    var str = String(text);
    if (state.lang === SOURCE || !state.exact) return str;
    var key = normalise(str);
    if (!key) return str;
    var out = translateCore(key);
    if (out === null) {
      // Les messages composés « Titre : détail » ou « A · B » sont traduits morceau par morceau.
      var parts = key.split(/(\s[·—:]\s|\s\/\s)/);
      if (parts.length > 1) {
        var changed = false;
        var mapped = parts.map(function (part, idx) {
          if (idx % 2 === 1) return part;
          var tr = translateCore(normalise(part));
          if (tr !== null) { changed = true; return tr; }
          return part;
        });
        if (changed) out = mapped.join('');
      }
    }
    if (out === null) return str;
    var lead = /^\s*/.exec(str)[0];
    var trail = /\s*$/.exec(str)[0];
    return lead + out + trail;
  }

  function skip(el) {
    for (var n = el; n && n.nodeType === 1; n = n.parentNode) {
      if (SKIP_TAGS[n.nodeName] || n.hasAttribute('data-i18n-skip') || n.isContentEditable) return true;
    }
    return false;
  }

  function translateText(node) {
    var parent = node.parentNode;
    if (!parent || parent.nodeType !== 1 || skip(parent)) return;
    var value = node.nodeValue;
    if (!value || !/[A-Za-zÀ-ÿ]/.test(value)) return;
    var next = t(value);
    if (next !== value) node.nodeValue = next;
  }

  function translateAttributes(el) {
    if (skip(el)) return;
    for (var i = 0; i < TRANSLATED_ATTRIBUTES.length; i++) {
      var name = TRANSLATED_ATTRIBUTES[i];
      if (!el.hasAttribute(name)) continue;
      var v = el.getAttribute(name);
      var next = t(v);
      if (next !== v) el.setAttribute(name, next);
    }
    if (el.nodeName === 'INPUT' && /^(submit|button|reset)$/i.test(el.type || '')) {
      var val = el.value;
      var tv = t(val);
      if (tv !== val) el.value = tv;
    }
    if (el.nodeName === 'META' && /^(description|og:title|og:description|twitter:title|twitter:description)$/i.test(el.getAttribute('name') || el.getAttribute('property') || '')) {
      var c = el.getAttribute('content');
      var tc = t(c);
      if (tc !== c) el.setAttribute('content', tc);
    }
  }

  function translateTree(root) {
    if (!root) return;
    if (root.nodeType === 3) { translateText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
    if (root.nodeType === 1) translateAttributes(root);
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, null);
    var node;
    while ((node = walker.nextNode())) {
      if (node.nodeType === 3) translateText(node); else translateAttributes(node);
    }
  }

  function observe() {
    if (state.observer || typeof MutationObserver === 'undefined') return;
    state.observer = new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        var r = records[i];
        if (r.type === 'childList') {
          for (var j = 0; j < r.addedNodes.length; j++) translateTree(r.addedNodes[j]);
        } else if (r.type === 'characterData') {
          translateText(r.target);
        } else if (r.type === 'attributes') {
          translateAttributes(r.target);
        }
      }
    });
    state.observer.observe(document.documentElement, {
      childList: true, subtree: true, characterData: true,
      attributes: true, attributeFilter: TRANSLATED_ATTRIBUTES.concat(['value', 'content'])
    });
  }

  function wrapDialogs() {
    ['alert', 'confirm', 'prompt'].forEach(function (name) {
      var original = window[name];
      if (typeof original !== 'function' || original.__gpubnbI18n) return;
      var wrapped = function (message) {
        var args = Array.prototype.slice.call(arguments);
        if (args.length) args[0] = t(message);
        return original.apply(window, args);
      };
      wrapped.__gpubnbI18n = true;
      window[name] = wrapped;
    });
  }

  function applyDocumentLanguage(code) {
    var info = byCode[code] || byCode[SOURCE];
    document.documentElement.setAttribute('lang', info.htmlLang || info.code);
    document.documentElement.setAttribute('dir', info.dir);
    document.documentElement.classList.toggle('i18n-rtl', info.dir === 'rtl');
  }

  function buildSelector() {
    if (document.querySelector('[data-gpubnb-lang-select]')) return;
    var wrap = document.createElement('label');
    wrap.className = 'gpubnb-lang';
    wrap.setAttribute('data-i18n-skip', '');
    var caption = document.createElement('span');
    caption.className = 'gpubnb-lang-label';
    caption.textContent = '🌐';
    caption.setAttribute('aria-hidden', 'true');
    var select = document.createElement('select');
    select.setAttribute('data-gpubnb-lang-select', '');
    select.setAttribute('aria-label', LABELS[state.lang] || LABELS.fr);
    select.title = LABELS[state.lang] || LABELS.fr;
    LANGUAGES.forEach(function (l) {
      var o = document.createElement('option');
      o.value = l.code;
      o.textContent = l.name;
      o.lang = l.htmlLang || l.code;
      o.dir = l.dir;
      if (l.code === state.lang) o.selected = true;
      select.appendChild(o);
    });
    select.addEventListener('change', function () { setLanguage(select.value); });
    wrap.appendChild(caption);
    wrap.appendChild(select);

    var host = document.querySelector('[data-i18n-slot]') ||
      document.querySelector('.header-actions') ||
      document.querySelector('header.site-header, header.account-header, .account-header, .site-header');
    if (host) {
      host.appendChild(wrap);
    } else {
      wrap.classList.add('gpubnb-lang-floating');
      document.body.appendChild(wrap);
    }
  }

  function ensureStyles() {
    if (document.querySelector('link[data-gpubnb-i18n-css]') || state.noStyles) return;
    var link = document.createElement('link');
    link.rel = 'stylesheet';
    link.href = state.base + 'i18n.css';
    link.setAttribute('data-gpubnb-i18n-css', '');
    document.head.appendChild(link);
  }

  function defaultLoader(code) {
    return fetch(state.base + 'locales/' + code + '.json', { credentials: 'same-origin', cache: 'no-cache' })
      .then(function (r) { if (!r.ok) throw new Error('locale_' + r.status); return r.json(); });
  }

  function reveal() { document.documentElement.style.removeProperty('visibility'); }

  function start() {
    if (state.started) return;
    state.started = true;
    wrapDialogs();
    applyDocumentLanguage(state.lang);
    var ready = function () {
      ensureStyles();
      buildSelector();
      if (state.lang !== SOURCE && state.exact) {
        translateTree(document.head && document.head.querySelector('title'));
        document.head && document.head.querySelectorAll('meta').forEach(translateAttributes);
        translateTree(document.body);
        observe();
      }
      reveal();
    };
    if (state.lang === SOURCE) {
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
      return;
    }
    // Masque brièvement la page pour éviter l'éclair de français ; jamais plus de 1,5 s.
    document.documentElement.style.visibility = 'hidden';
    var timer = setTimeout(reveal, 1500);
    (state.loader || defaultLoader)(state.lang).then(function (dict) {
      compile(dict && dict.default ? dict.default : dict);
    }).catch(function () {
      state.exact = null;
    }).then(function () {
      clearTimeout(timer);
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
    });
  }

  function setLanguage(code, options) {
    if (!byCode[code]) return;
    safeStorage('set', code);
    if (options && options.reload === false) return;
    if (code === state.lang) return;
    // Rechargement : garantit que tous les textes repartent du français source.
    try {
      var url = new URL(window.location.href);
      if (url.searchParams.has('lang')) { url.searchParams.set('lang', code); window.location.replace(url.toString()); return; }
    } catch (_) { /* URL non supportée */ }
    window.location.reload();
  }

  function init(options) {
    options = options || {};
    if (options.loader) state.loader = options.loader;
    if (typeof options.base === 'string') state.base = options.base;
    if (options.noStyles) state.noStyles = true;
    state.lang = options.lang && byCode[options.lang] ? options.lang : resolveLanguage();
    start();
    return api;
  }

  var api = {
    languages: LANGUAGES.slice(),
    get lang() { return state.lang; },
    t: t,
    init: init,
    setLanguage: setLanguage,
    isRtl: function () { return (byCode[state.lang] || {}).dir === 'rtl'; }
  };
  window.GPUBNB_I18N = api;

  // Chargé par <script src="…/i18n.js"> : démarrage automatique, chemin relatif au script.
  var current = document.currentScript;
  if (current && !current.hasAttribute('data-manual')) {
    var src = current.getAttribute('src') || '';
    init({ base: src.replace(/i18n\.js(\?.*)?$/, '') });
  }
})();
