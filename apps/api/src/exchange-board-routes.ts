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
const SAVE_MS = 1_000;

export function registerExchangeBoardRoutes(app: FastifyInstance, store: BoardStore, directory = path.resolve(process.cwd(), '../../asset-exchange')): void {
  if ('eval' in store && typeof store.eval === 'function') {
    registerWebTrial(app, store as BoardStore & Parameters<typeof registerWebTrial>[1]);
  }
  let opening: Promise<Board> | null = null;
  let latest: unknown = null;
  let timer: NodeJS.Timeout | null = null;

  const write = async (): Promise<void> => {
    timer = null;
    const state = latest;
    latest = null;
    if (state === null) return;
    try { await store.set(KEY, JSON.stringify(state)); } catch (err) {
      app.log.error({ err }, 'exchange_board_not_saved');
      latest ??= state;
      timer ??= setTimeout(() => void write(), 10 * SAVE_MS);
    }
  };
  const save = (state: unknown): void => { latest = state; timer ??= setTimeout(() => void write(), SAVE_MS); };

  const open = (): Promise<Board> => {
    opening ??= (async () => {
      const { createBoard, readClosed } = await import(pathToFileURL(path.join(directory, 'app/board.mjs')).href) as BoardModule;
      const text = await store.get(KEY);
      let saved: unknown = null;
      try { saved = text ? JSON.parse(text) : null; } catch { app.log.error('exchange_board_unreadable'); }
      return createBoard({ saved, save, closed: readClosed(process.env.EXCHANGE_CLOSED) });
    })().catch((error: unknown) => { opening = null; throw error; });
    return opening;
  };

  const answer = async (use: (board: Board) => unknown): Promise<{ code: number; value: unknown }> => {
    let board: Board;
    try { board = await open(); } catch (err) {
      app.log.error({ err }, 'exchange_board_unavailable');
      return { code: 503, value: { error: 'unavailable' } };
    }
    try { return { code: 200, value: await use(board) }; } catch (error) {
      const message = error instanceof Error ? error.message : '';
      if (message === 'full') return { code: 503, value: { error: 'full' } };
      return { code: 400, value: { error: message === 'clock' ? 'clock' : 'refused' } };
    }
  };

  const limits = (max: number) => ({ config: { rateLimit: { max, timeWindow: '1 minute' } }, bodyLimit: 512 * 1024 });
  app.post('/exchange/board/sync', limits(120), async (req, reply) => {
    const { code, value } = await answer((board) => board.sync(req.body));
    return reply.code(code).send(value);
  });
  app.post('/exchange/board/wait', limits(120), async (req, reply) => {
    const { code, value } = await answer((board) => board.wait(req.body));
    return reply.code(code).send(value);
  });
  app.addHook('onClose', async () => { if (timer) { clearTimeout(timer); await write(); } });
}
