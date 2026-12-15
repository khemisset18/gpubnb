// License text identification by Sørensen-Dice similarity of normalised word bigrams
// against SPDX reference texts (same principle as askalono). Copyright and title lines
// are excluded on both sides so that holders and years do not influence the result.
// A copyright statement starts with the word followed by a symbol, a year, "by" or a
// capitalised holder name. Wrapped body text such as "copyright notice" or "COPYRIGHT
// HOLDERS BE LIABLE" is kept.
const COPYRIGHT = /^\s*((portions\s+)?copyright\s*(\(c\)|©|\d{4}|by\b|[A-Z][a-z]|[A-Z]\.)|\(c\)\s*\d{4}|©\s*\d{4}|all rights reserved\.?\s*$)/i;
const TITLE = /^\s*\(?\s*(the\s+)?([\w.-]+\s+){0,3}(licen[cs]e|software license)(\s*\(\w+\))?\s*\)?\s*:?\s*$/i;

export function normaliseLicenseText(text) {
  return text
    .replace(/\r\n?/g, '\n')
    .split('\n')
    .filter(line => !COPYRIGHT.test(line) && !TITLE.test(line))
    .join(' ')
    .toLowerCase()
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/[‘’`´]/g, "'")
    .replace(/[“”]/g, '"')
    .replace(/licen[cs]e/g, 'license')
    .replace(/[^a-z0-9']+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
}

const bigrams = words => {
  const counts = new Map();
  for (let i = 0; i + 1 < words.length; i += 1) {
    const key = `${words[i]} ${words[i + 1]}`;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return counts;
};

export function dice(left, right) {
  let shared = 0;
  let total = 0;
  for (const count of left.values()) total += count;
  for (const count of right.values()) total += count;
  for (const [key, count] of left) shared += Math.min(count, right.get(key) ?? 0);
  return total === 0 ? 0 : (2 * shared) / total;
}

export function createLicenseMatcher(references) {
  const prepared = Object.entries(references).map(([id, text]) => ({ id, grams: bigrams(normaliseLicenseText(text)) }));
  return text => {
    const grams = bigrams(normaliseLicenseText(text));
    return prepared
      .map(reference => ({ id: reference.id, score: Math.round(dice(grams, reference.grams) * 10000) / 10000 }))
      .sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
  };
}

// Strict SPDX expression support for the forms present in npm metadata: a single
// identifier, or a disjunction / conjunction of identifiers without nesting.
export function parseSpdxExpression(expression) {
  if (typeof expression !== 'string') return null;
  const text = expression.trim().replace(/^\((.*)\)$/, '$1').trim();
  const identifier = /^[A-Za-z0-9.+-]+$/;
  for (const operator of [' OR ', ' AND ']) {
    if (text.includes(operator)) {
      const parts = text.split(operator).map(part => part.trim());
      if (parts.some(part => !identifier.test(part) || / (OR|AND|WITH) /.test(part))) return null;
      return { operator: operator.trim(), licenses: parts };
    }
  }
  if (!identifier.test(text) || / WITH /.test(text)) return null;
  return { operator: null, licenses: [text] };
}

// ---------------------------------------------------------------------------
// SPDX template matching (License List matching guidelines, word-level).
// Literal template text must appear word for word and in order; punctuation and
// whitespace between words are tolerated. <<var>> sections use the regular
// expression published by SPDX. Copyright variables are captured and validated so
// that they cannot absorb additional licensing terms.
// ---------------------------------------------------------------------------
const VAR = /^<<var;name="((?:[^"\\]|\\.)*)";original="((?:[^"\\]|\\.)*)";match="((?:[^"\\]|\\.)*)">>/;
const SEPARATOR = '[^a-z0-9]*';

export function canonicaliseText(text) {
  return text
    .replace(/\r\n?/g, '\n')
    .toLowerCase()
    .replace(/[‘’`´]/g, "'")
    .replace(/[“”«»]/g, '"')
    .replace(/[‐‑‒–—―]/g, '-')
    .replace(/©|&copy;/g, '(c)')
    .replace(/https:\/\//g, 'http://')
    .replace(/\blicence/g, 'license')
    .replace(/[ \t\f\v\u00a0]+/g, ' ')
    .replace(/ ?\n[ \n]*/g, '\n')
    .trim();
}

const literalPattern = text => {
  const words = canonicaliseText(text).replace(/https?:\/\//g, 'http://').match(/[a-z0-9]+/g) ?? [];
  return words.map(word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join(SEPARATOR);
};

// SPDX variable expressions assume single-line text. They are rewritten to span line
// breaks with bounded, lazy repetition so that matching stays linear in practice.
const boundVariable = expression => expression
  .replace(/(?<!\\)\.\{(\d+),(\d+)\}/g, '[\\s\\S]{$1,$2}?')
  .replace(/(?<!\\)\.\+/g, '[\\s\\S]{1,300}?')
  .replace(/(?<!\\)\.\*/g, '[\\s\\S]{0,300}?')
  .replace(/\\s\+/g, '\\s+')
  .replace(/(?<![\\[])(?<!\\)\.(?![*+{])/g, '[\\s\\S]');

const literalWords = template => canonicaliseText(template.replace(/<<[^>]*>>/g, ' ')).match(/[a-z0-9]+/g) ?? [];

export function compileTemplate(template) {
  let index = 0;
  let varCount = 0;
  const copyrightGroups = [];
  const parse = () => {
    const parts = [];
    let literal = '';
    const flush = () => {
      const pattern = literalPattern(literal);
      if (pattern) parts.push(pattern);
      literal = '';
    };
    while (index < template.length) {
      if (template.startsWith('<<beginOptional>>', index)) {
        flush();
        index += '<<beginOptional>>'.length;
        parts.push(`(?:${parse()})?`);
      } else if (template.startsWith('<<endOptional>>', index)) {
        flush();
        index += '<<endOptional>>'.length;
        return parts.join(SEPARATOR);
      } else if (template.startsWith('<<var;', index)) {
        flush();
        const match = VAR.exec(template.slice(index));
        if (!match) throw new Error(`invalid SPDX template variable at ${index}`);
        index += match[0].length;
        const name = match[1];
        const expression = boundVariable(match[3].replace(/\\"/g, '"'));
        const group = `v${varCount += 1}`;
        if (/copyright$/i.test(name) || name === 'title') copyrightGroups.push(group);
        // Variable text is free-form; it is matched on canonicalised input.
        parts.push(`(?<${group}>${/copyright$/i.test(name) ? '[\\s\\S]{0,5000}?' : `(?:${expression})`})`);
      } else {
        literal += template[index];
        index += 1;
      }
    }
    flush();
    return parts.join(SEPARATOR);
  };
  const body = parse();
  return { regex: new RegExp(`^${SEPARATOR}${body}${SEPARATOR}$`, 'i'), copyrightGroups, words: new Set(literalWords(template)) };
}

const LEGAL_TERMS = /\b(not|no|must|shall|may|prohibit\w*|restrict\w*|forbid\w*|commercial|royalt\w*|fee|pay\w*|grant\w*|permission|permit\w*|use|distribut\w*|licen[cs]\w*|terms?|condition\w*|exclusive|evaluation|trial|military|government|except\w*|unless|only)\b/i;

// A captured copyright region may only hold copyright statements, holder names,
// contact details and titles. Any wording with legal effect leaves the match unproven,
// including wording appended to a copyright line or hidden in a title.
const inertRemainder = line => line
  .replace(/https?:\/\/\S+/gi, ' ')
  .replace(/<[^>\s]+@[^>\s]+>|[\w.+-]+@[\w-]+(\.[\w-]+)+/g, ' ')
  .replace(/all rights reserved\.?/gi, ' ')
  .replace(/^\s*(portions\s+)?(copyright|\(c\)|©)\b/i, ' ')
  .replace(/\b(software\s+)?licen[cs]e\s*(\(\w+\))?\s*\)?\s*:?\s*$/i, ' ');

export function copyrightRegionIsInert(text) {
  const lines = text.split(/\n/).map(line => line.trim()).filter(Boolean);
  return lines.every(line => {
    const rest = inertRemainder(line);
    if (LEGAL_TERMS.test(rest)) return false;
    return COPYRIGHT.test(line) || /^(\(c\)|copyright)\b/i.test(line) || TITLE.test(line)
      || /^[^a-z]*$/i.test(line) || rest.split(/\s+/).filter(Boolean).length <= 12;
  });
}

export function createTemplateMatcher(templates) {
  const compiled = Object.entries(templates).map(([id, template]) => ({ id, ...compileTemplate(template) }));
  return text => {
    const canonical = canonicaliseText(text);
    const present = new Set(canonical.match(/[a-z0-9]+/g) ?? []);
    const matches = [];
    for (const { id, regex, copyrightGroups, words } of compiled) {
      let missing = 0;
      for (const word of words) if (!present.has(word)) missing += 1;
      if (missing > words.size * 0.2) continue;
      const match = regex.exec(canonical);
      if (!match) continue;
      const inert = copyrightGroups.every(group => copyrightRegionIsInert(match.groups?.[group] ?? ''));
      matches.push({ id, inert });
    }
    return matches;
  };
}

const SEGMENT_BREAK = /^\s*(?:"{3}|(?:-\s*){3,}|(?:=\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,}|#{1,6}\s.*|-->.*)\s*$/;
const METADATA = /^\s*(license|licence|by|repository|author|authors|source|homepage)\s*:\s*(.*)$/i;

// Informative sentences that frequently join aggregated licence texts. They grant or
// restrict nothing; a sentence listing licences is accepted only if every licence it
// names is approved.
const CONNECTIVE_STATEMENTS = [
  /^this is a derivative work based on:?\s*<?https?:\/\/\S+?>?\.?\s*(which is licensed:?)?$/i,
  /^which is licensed:?$/i,
  /^bundled with:?\s*<?https?:\/\/\S+?>?\.?$/i,
  /^[\w.@/-]+ is (released|licensed) under the ([\w.-]+) licen[cs]e:?$/i,
  /^this software includes bundled third-party dependencies\. the licenses and copyright notices for these dependencies are available in `?[\w./-]+`? within the distributed package\.$/i,
  /^third party bundled dependencies(\s*-\s*https?:\/\/\S+)*$/i,
];
const LISTED_LICENSES = /^the published [\w.@/-]+ artifact additionally contains code with the following licenses:\s*(.+)$/i;

function connectiveStatement(segment, isApproved) {
  const sentence = segment.replace(/\s+/g, ' ').trim();
  if (CONNECTIVE_STATEMENTS.some(pattern => pattern.test(sentence))) {
    const named = /is (released|licensed) under the ([\w.-]+) licen[cs]e/i.exec(sentence);
    return !named || isApproved(named[2]);
  }
  const listed = LISTED_LICENSES.exec(sentence);
  return Boolean(listed && listed[1].split(/\s*,\s*/).every(id => isApproved(id.trim())));
}

// Splits a license file into the independent texts it aggregates (projects that
// bundle third-party code append their notices, separated by rules or headings).
export function segmentLicenseFile(text) {
  const segments = [];
  let current = [];
  const push = () => {
    const body = current.join('\n').trim();
    if (body) segments.push(body);
    current = [];
  };
  for (const raw of text.replace(/\r\n?/g, '\n').split('\n')) {
    const line = raw.replace(/^\s*>\s?/, '');
    if (SEGMENT_BREAK.test(raw)) {
      push();
      if (/^\s*#{1,6}\s/.test(raw) || /^\s*-->/.test(raw)) segments.push(raw.trim());
      continue;
    }
    current.push(line);
  }
  push();
  return segments;
}

export function classifyLicenseFile(text, { matchTemplate, isApproved, window = 32 }) {
  const accepted = matches => [...new Set(matches.filter(match => match.inert).map(match => match.id))];
  const whole = accepted(matchTemplate(text));
  if (whole.length) return { licenses: whole, segments: [{ kind: 'license', ids: whole }], unresolved: [] };
  const parts = segmentLicenseFile(text);
  const segments = [];
  const unresolved = [];
  const licenses = new Set();
  for (let start = 0; start < parts.length;) {
    let found = null;
    for (let end = Math.min(parts.length, start + window); end > start && !found; end -= 1) {
      const text = parts.slice(start, end).join('\n');
      let ids = accepted(matchTemplate(text));
      if (!ids.length) {
        // A licence text may be introduced by one informative paragraph in the same block.
        const [lead, ...rest] = text.split(/\n\s*\n/);
        if (rest.length && connectiveStatement(lead, isApproved)) ids = accepted(matchTemplate(rest.join('\n\n')));
      }
      if (ids.length) found = { end, ids };
    }
    if (found) {
      segments.push({ kind: 'license', ids: found.ids });
      for (const id of found.ids) licenses.add(id);
      start = found.end;
      continue;
    }
    const segment = parts[start];
    start += 1;
    const metadata = segment.split('\n').map(line => METADATA.exec(line)).filter(Boolean);
    const words = canonicaliseText(segment).split(/\s+/).filter(Boolean).length;
    const declared = metadata.filter(match => /^licen[cs]e$/i.test(match[1])).map(match => match[2].trim());
    if (declared.length && declared.every(expression => isApproved(expression))) {
      segments.push({ kind: 'declared', expressions: declared });
      continue;
    }
    if (connectiveStatement(segment, isApproved)) {
      segments.push({ kind: 'connective' });
      continue;
    }
    const prose = segment.split('\n').filter(line => !METADATA.test(line) && !/^\s*(#{1,6}\s|-->)/.test(line)).join(' ');
    if (words <= 40 && !LEGAL_TERMS.test(prose)) {
      segments.push({ kind: 'connective' });
      continue;
    }
    unresolved.push(segment.slice(0, 600));
  }
  return { licenses: [...licenses], segments, unresolved };
}
