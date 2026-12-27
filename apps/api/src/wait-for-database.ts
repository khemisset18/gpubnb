// Runs the migrations before the server starts: node dist/wait-for-database.js <command> [arguments]
//
// The database accepts a fixed number of sessions. During an update the old server keeps its own until the new one is seen
// as healthy: when the old one holds them all, each waits for the other and no update ever succeeds (27 December 2026).
// For that one refusal, and no other, this program answers the health check, refuses everything else, and tries again: the
// host then stops the old server and the sessions are free. The real server never starts before the migrations are done.
import { spawn } from 'node:child_process';
import { createServer, type Server } from 'node:http';

export const databaseIsFull = (text: string): boolean => /EMAXCONNSESSION|max clients reached/i.test(text);

type Options = { run: () => Promise<{ code: number; text: string }>; port: number; host?: string; everyMs?: number; patienceMs?: number; say?: (line: string) => void };

export async function waitForDatabase({ run, port, host = '0.0.0.0', everyMs = 5_000, patienceMs = 300_000, say = console.log }: Options): Promise<number> {
  const until = Date.now() + patienceMs;
  let holding: Server | null = null;
  try {
    for (;;) {
      const { code, text } = await run();
      if (code === 0 || !databaseIsFull(text) || Date.now() > until) return code;
      if (!holding) {
        say('database full: waiting for the old server to leave');
        holding = createServer((request, response) => {
          const healthy = request.url === '/health';
          response.writeHead(healthy ? 200 : 503, { 'content-type': 'application/json', 'retry-after': '10' });
          response.end(JSON.stringify(healthy ? { ok: true, starting: true } : { error: 'starting' }));
        });
        const server = holding;
        await new Promise<void>((resolve, reject) => { server.once('error', reject); server.listen(port, host, resolve); });
      }
      await new Promise((resolve) => { setTimeout(resolve, everyMs); });
    }
  } finally {
    const server = holding;
    if (server) await new Promise<void>((resolve) => { server.close(() => resolve()); server.closeAllConnections(); });
  }
}

const [, script, command, ...args] = process.argv;
if (command && /wait-for-database\.js$/.test(script ?? '')) {
  const run = () => new Promise<{ code: number; text: string }>((resolve) => {
    const child = spawn(command, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let text = '';
    for (const [from, to] of [[child.stdout, process.stdout], [child.stderr, process.stderr]] as const) {
      from.on('data', (chunk: Buffer) => { text = (text + chunk.toString()).slice(-20_000); to.write(chunk); });
    }
    child.once('error', (error) => resolve({ code: 1, text: error.message }));
    child.once('close', (code) => resolve({ code: code ?? 1, text }));
  });
  process.once('SIGTERM', () => process.exit(143));
  process.exit(await waitForDatabase({ run, port: Number(process.env.PORT ?? 8787), host: process.env.API_BIND_HOST || '0.0.0.0' }));
}
