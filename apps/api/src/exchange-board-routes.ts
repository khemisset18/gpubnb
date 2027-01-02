import { registerNetworkReads } from './exchange-networks.js';
import { registerWebTrial } from './exchange-web-trial.js';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import type { FastifyInstance } from 'fastify';

// Shared order book of the direct exchange: signed offers and signed messages only, never a coin or a key.
// The rules are those of asset-exchange/app/board.mjs, the same file the user's program is tested with.
type Board = {
  sync(body: unknown): Record<string, unknown>;
  wait(body: unknown): Promise<{ changed: boolean }>;
  export(): Record<string, unknown>;
};
type BoardModule = { createBoard(options: { saved?: unknown; save?: (state: unknown) => void; closed?: string[] }): Board; readClosed(text: unknown): string[] };
export type BoardStore = { get(key: string): Promise<string | null>; set(key: string, value: string): Promise<unknown> };

const KEY = 'exchange:board:v1';
// Only replace the snapshot read by this worker. No expiry on the shared book.
const COMMIT = `
local current = redis.call('GET', KEYS[1]) or ''
if current ~= ARGV[1] then return 0 end
redis.call('SET', KEYS[1], ARGV[2])
return 1`;

export function registerExchangeBoardRoutes(app: FastifyInstance, store: BoardStore, directory = path.resolve(process.cwd(), '../../asset-exchange')): void {
  registerNetworkReads(app);
  const redis = 'eval' in store && typeof store.eval === 'function'
    ? store as BoardStore & Parameters<typeof registerWebTrial>[1] : null;
  if (redis) registerWebTrial(app, redis);

  let cached: { raw: string | null; board: Board } | undefined;
  let dirty = false;
  let tail = Promise.resolve();
  let queued = 0;
  type Answer = { code: number; value: unknown };
  const unavailable = { code: 503, value: { error: 'unavailable' } };
  const refused = (error: unknown): Answer => {
    const message = error instanceof Error ? error.message : '';
    if (message === 'full') return { code: 503, value: { error: 'full' } };
    return { code: 400, value: { error: message === 'clock' ? 'clock' : 'refused' } };
  };

  async function open(raw: string | null): Promise<Board> {
    if (cached?.raw === raw) return cached.board;
    const { createBoard, readClosed } = await import(pathToFileURL(path.join(directory, 'app/board.mjs')).href) as BoardModule;
    const saved = raw === null ? null : JSON.parse(raw);
    if (raw !== null && (!saved || typeof saved.epoch !== 'string' || !Number.isSafeInteger(saved.next) ||
        saved.next < 1 || ![saved.mail, saved.offers, saved.cancellations].every(Array.isArray))) {
      throw Error('invalid board snapshot');
    }
    const board = createBoard({ saved, save: () => { dirty = true; }, closed: readClosed(process.env.EXCHANGE_CLOSED) });
    cached = { raw, board };
    return board;
  }

  // Serialise mutations in this process. A long poll releases its slot as
  // soon as its listener is registered, so writers can still wake it up.
  async function answer(body: unknown, wait: boolean): Promise<Answer> {
    if (queued >= 128) return unavailable;
    queued++;
    const previous = tail;
    let release!: () => void;
    tail = new Promise<void>(resolve => { release = resolve; });
    await previous;
    try {
      for (let attempt = 0; attempt < 4; attempt++) {
        const raw = await store.get(KEY);
        const board = await open(raw);
        dirty = false;
        let value: unknown;
        try {
          if (wait) return board.wait(body).then(result => ({ code: 200, value: result }), refused);
          value = board.sync(body);
        } catch (error) {
          if (!wait) cached = undefined;
          return refused(error);
        }
        if (dirty) {
          const next = JSON.stringify(board.export());
          // Production uses Redis. Single-process fixtures use a plain store.
          if (redis) {
            const result = await redis.eval(COMMIT, 1, KEY, raw ?? '', next);
            if (result === 0) { cached = undefined; continue; }
            if (result !== 1) throw Error('board commit not acknowledged');
          } else {
            await store.set(KEY, next);
          }
          cached = { raw: next, board };
        }
        return { code: 200, value };
      }
      return unavailable;
    } catch {
      cached = undefined;
      app.log.error('exchange_board_unavailable');
      return unavailable;
    } finally {
      queued--;
      release();
    }
  }

  const limits = (max: number) => ({ config: { rateLimit: { max, timeWindow: '1 minute' } }, bodyLimit: 512 * 1024 });
  // Static proxy strips /api. Direct web clients retain it. Both use the same book.
  for (const route of ['/exchange/board/sync', '/api/exchange/board/sync']) app.post(route, limits(120), async (req, reply) => {
    const { code, value } = await answer(req.body, false);
    return reply.code(code).send(value);
  });
  app.post('/exchange/board/wait', limits(120), async (req, reply) => {
    const { code, value } = await answer(req.body, true);
    return reply.code(code).send(value);
  });
}
