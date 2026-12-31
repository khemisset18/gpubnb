import type WebSocket from 'ws';

// One permanent connection per Host for live pictures, sound, keys and mouse. The signed requests it
// replaces cost a database read, several Redis calls and an answer to wait for on every picture batch.
//
// Host -> site: one byte of kind, sixteen bytes of channel, then the frame exactly as it was received.
// Site -> Host: the same JSON orders as `next-batch`, one per message.
export const LIVE_KIND_BINARY = 1;
export const LIVE_KIND_TEXT = 2;
export const LIVE_KIND_CLOSE = 3;
export const LIVE_KIND_ALIVE = 4;
export const LIVE_HEADER_BYTES = 17;
const HOST_BUFFERED_LIMIT_BYTES = 32 * 1024 * 1024;
// Asked and answered with ordinary messages: on the public site, WebSocket's own pings did not come back
// and a healthy link was cut every 20 to 40 seconds.
const ALIVE_MS = 10_000;
const SILENCE_MS = 45_000;
const RECHECK_MS = 30_000;
const RENTALS_MS = 3_000;

export type LiveFrame = { kind: number; channelId: string; payload: Buffer };

export function decodeLiveFrame(message: Buffer): LiveFrame | null {
  if (message.length < LIVE_HEADER_BYTES) return null;
  const kind = message[0];
  if (kind !== LIVE_KIND_BINARY && kind !== LIVE_KIND_TEXT && kind !== LIVE_KIND_CLOSE && kind !== LIVE_KIND_ALIVE) return null;
  const hex = message.toString('hex', 1, LIVE_HEADER_BYTES);
  const payload = message.subarray(LIVE_HEADER_BYTES);
  if ((kind === LIVE_KIND_CLOSE || kind === LIVE_KIND_ALIVE) && payload.length > 0) return null;
  return { kind, payload, channelId: `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}` };
}

export type LiveChannel = {
  /** Returns a promise only when the browser is too slow: the Host is not read until it settles. */
  receive(payload: Buffer, binary: boolean): Promise<void> | void;
  upstreamClosed(): void;
  linkLost(): void;
};

export class LiveLink {
  private readonly channels = new Map<string, LiveChannel>();
  private readonly timers: NodeJS.Timeout[];
  private waiting = 0;
  private heardAt = Date.now();
  private ended = false;
  private active = false;
  private wakes = false;

  /** `answers`: this Host replies to `alive`. The first one with this link does not: its connection alone tells. */
  constructor(private readonly ws: WebSocket, answers: boolean, stillAllowed: () => Promise<boolean>, private readonly onEnd: (reason: string) => void) {
    ws.on('message', (data: WebSocket.Data) => this.message(data));
    ws.on('error', error => this.end(`error:${error.message}`));
    ws.on('close', code => this.end(`closed:${code}`));
    this.timers = [
      setInterval(() => {
        if (!answers || this.waiting > 0) return;
        if (Date.now() - this.heardAt > SILENCE_MS) { this.end('silent'); return; }
        ws.send('{"kind":"alive"}');
      }, ALIVE_MS),
      setInterval(() => {
        // Every signed request used to prove that the machine is still allowed: so does this link.
        stillAllowed().then(allowed => { if (!allowed) this.end('machine_refused'); }, () => { /* the database is away: ask again */ });
      }, RECHECK_MS),
    ];
    for (const timer of this.timers) timer.unref();
  }

  /** The Host stops asking: it is called when a rental changes or a request waits for it. */
  watch(rentals: () => Promise<string[]>): void {
    let known: string | null = null, asking = false;
    const look = async () => {
      if (asking || this.ended) return;
      asking = true;
      try {
        const now = await rentals(), text = JSON.stringify(now);
        this.active = now.length > 0;
        if (text !== known) { known = text; this.wake(); }
      } catch { /* the database is away: ask again */ } finally { asking = false; }
    };
    void look();
    const timer = setInterval(() => void look(), RENTALS_MS);
    timer.unref(); this.timers.push(timer); this.wakes = true;
  }

  wake(): void { if (this.wakes && this.usable) this.ws.send(JSON.stringify({ kind: 'wake', active: this.active })); }

  get usable(): boolean { return !this.ended && this.ws.readyState === this.ws.OPEN; }

  attach(channelId: string, channel: LiveChannel): void { this.channels.set(channelId, channel); }
  detach(channelId: string): void { this.channels.delete(channelId); }

  /** False when the Host no longer takes its orders. */
  order(item: unknown): boolean {
    if (!this.usable || this.ws.bufferedAmount > HOST_BUFFERED_LIMIT_BYTES) return false;
    this.ws.send(JSON.stringify(item));
    return true;
  }

  end(reason: string): void {
    if (this.ended) return;
    this.ended = true;
    for (const timer of this.timers) clearInterval(timer);
    this.ws.terminate();
    this.onEnd(reason);
    const channels = [...this.channels.values()];
    this.channels.clear();
    for (const channel of channels) channel.linkLost();
  }

  private message(data: WebSocket.Data): void {
    if (this.ended) return;
    this.heardAt = Date.now();
    const frame = Buffer.isBuffer(data) ? decodeLiveFrame(data) : null;
    if (!frame) { this.end('invalid_message'); return; }
    if (frame.kind === LIVE_KIND_ALIVE) return;
    const channel = this.channels.get(frame.channelId);
    if (!channel) return; // the browser has just left
    if (frame.kind === LIVE_KIND_CLOSE) { this.detach(frame.channelId); channel.upstreamClosed(); return; }
    const slow = channel.receive(frame.payload, frame.kind === LIVE_KIND_BINARY);
    if (slow) this.hold(slow);
  }

  private hold(slow: Promise<void>): void {
    const socket = (this.ws as unknown as { _socket?: { pause(): void; resume(): void } })._socket;
    if (this.waiting++ === 0) socket?.pause();
    void slow.finally(() => { if (--this.waiting === 0 && !this.ended) { this.heardAt = Date.now(); socket?.resume(); } });
  }
}

/** The link of each machine whose Host is connected to this very process. */
export class LiveLinks {
  private readonly links = new Map<string, LiveLink>();

  accept(machineId: string, ws: WebSocket, answers: boolean, stillAllowed: () => Promise<boolean>, onEnd: (reason: string) => void): LiveLink {
    this.links.get(machineId)?.end('replaced'); // the Host came back before its old connection was seen dead
    const link: LiveLink = new LiveLink(ws, answers, stillAllowed, reason => {
      if (this.links.get(machineId) === link) this.links.delete(machineId);
      onEnd(reason);
    });
    this.links.set(machineId, link);
    return link;
  }

  find(machineId: string): LiveLink | null {
    const link = this.links.get(machineId);
    return link?.usable ? link : null;
  }

  end(): void { for (const link of [...this.links.values()]) link.end('site_stopping'); }
}
