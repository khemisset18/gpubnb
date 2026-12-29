import { createHash, randomBytes } from 'node:crypto';
import type { FastifyInstance } from 'fastify';
import type {} from '@fastify/cookie';

// A separate reservation book. No keys, balances, destinations or settlement operations.
const KEY = 'exchange:web-trial:v1';
const COOKIE = '__Host-gpubnb-exchange-trial';
const ASSETS = new Set(['bitcoin','litecoin','bitcoin-cash','dogecoin','zcash','pearl','ethereum','solana']);
const MINUTE = 60000;
type Row = {
  id: string; maker: string; taker?: string; a: string; b: string; x: string; y: string;
  status: 'open' | 'held' | 'confirmed' | 'cancelled'; expires: number;
};
type Store = {
  get(key: string): Promise<string | null>;
  eval(script: string, count: number, ...args: string[]): Promise<unknown>;
};
const CAS = `
local old = redis.call('GET', KEYS[1]) or ''
if old ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2], 'EX', 1200)
return 1`;

function update(rows: Row[], body: Record<string, unknown>, me: string, now: number): boolean {
  const { action, id, a, b, x, y } = body;
  if (typeof id !== 'string' || !/^[0-9a-f]{32}$/.test(id)) return false;
  const row = rows.find(r => r.id === id);
  if (action === 'publish') {
    if (typeof a !== 'string' || typeof b !== 'string' || !ASSETS.has(a) || !ASSETS.has(b) || a === b ||
        typeof x !== 'string' || typeof y !== 'string' || !/^[1-9][0-9]{0,49}$/.test(x) || !/^[1-9][0-9]{0,49}$/.test(y)) return false;
    if (row) return row.maker === me && row.a === a && row.b === b && row.x === x && row.y === y && row.status === 'open';
    if (rows.length >= 200 || rows.filter(r => r.maker === me).length >= 10) return false;
    rows.push({ id, maker: me, a, b, x, y, status: 'open', expires: now + 15 * MINUTE });
    return true;
  }
  if (!row || row.expires <= now || !['open','held'].includes(row.status)) return false;
  if (action === 'reserve' && row.status === 'open' && row.maker !== me &&
      row.a === a && row.b === b && row.x === x && row.y === y && row.expires === body.expires) {
    row.taker = me;
    row.status = 'held';
    row.expires = Math.min(row.expires, now + 2 * MINUTE);
    return true;
  }
  if (action === 'confirm' && row.maker === me && row.status === 'held') row.status = 'confirmed';
  else if (action === 'cancel' && (row.maker === me || row.taker === me)) row.status = 'cancelled';
  else return false;
  row.expires = now + 5 * MINUTE;
  return true;
}

export function registerWebTrial(app: FastifyInstance, store: Store): void {
  app.post('/exchange/web-trial', { bodyLimit: 1024, config: { rateLimit: { max: 40, timeWindow: '1 minute' } } }, async (req, reply) => {
    reply.header('Cache-Control', 'no-store');
    const body = req.body as Record<string, unknown>;
    if (req.headers['x-exchange-trial'] !== '1' || req.headers['sec-fetch-site'] !== 'same-origin' ||
        !body || typeof body !== 'object' || Array.isArray(body) ||
        Object.keys(body).some(k => !['action','id','a','b','x','y','expires'].includes(k))) {
      return reply.code(400).send({ error: 'invalid' });
    }
    let token = req.cookies[COOKIE];
    if (!token || !/^[a-f0-9]{64}$/.test(token)) {
      if (body.action !== 'list') return reply.code(401).send({ error: 'session' });
      token = randomBytes(32).toString('hex');
      reply.setCookie(COOKIE, token, { secure: true, httpOnly: true, sameSite: 'strict', path: '/', maxAge: 86400 });
    }
    const me = createHash('sha256').update(token).digest('hex');
    for (let attempt = 0; attempt < 5; attempt++) {
      const raw = await store.get(KEY);
      const now = Date.now();
      const rows = (JSON.parse(raw ?? '[]') as Row[]).filter(r => r.expires > now);
      if (body.action !== 'list') {
        if (!update(rows, body, me, now)) return reply.code(409).send({ error: 'unavailable' });
        if (await store.eval(CAS, 1, KEY, raw ?? '', JSON.stringify(rows)) !== 1) continue;
      }
      return { trial: true, now, rows: rows.filter(r => r.status === 'open' || r.maker === me || r.taker === me)
        .map(({ maker, taker, ...r }) => ({ ...r, role: maker === me ? 'maker' : taker === me ? 'taker' : 'visitor' })) };
    }
    return reply.code(409).send({ error: 'busy' });
  });
}
