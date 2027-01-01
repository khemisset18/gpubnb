import type { Redis } from 'ioredis';

// The free host of this site carries 5 GB a month, and suspends everything beyond: listings, sign-in, rentals.
// Game pictures normally go straight from one computer to the other. When they cannot, they may use only this share.
export const PICTURE_SHARE_SPENT = 4008;
const SHARE_BYTES = 2_500_000_000;
const WRITE_MS = 5_000;
const KEEP_SECONDS = 40 * 86_400;
const month = () => `workspace-relay:bytes:${new Date().toISOString().slice(0, 7)}`;

export class RelayShare {
  private waiting = 0;
  private writtenAt = Date.now();

  constructor(private readonly redis: Pick<Redis, 'incrby' | 'expire'>, private readonly limit = SHARE_BYTES) {}

  add(bytes: number): void {
    this.waiting += bytes;
    if (Date.now() - this.writtenAt > WRITE_MS) void this.total().catch(() => { /* counted with the next ones */ });
  }

  /** A counter that does not answer never stops a game. */
  async spent(): Promise<boolean> { return this.total().then(total => total >= this.limit, () => false); }

  private async total(): Promise<number> {
    const bytes = this.waiting, key = month();
    this.waiting = 0; this.writtenAt = Date.now();
    try {
      const total = await this.redis.incrby(key, bytes);
      await this.redis.expire(key, KEEP_SECONDS);
      return total;
    } catch (error) { this.waiting += bytes; throw error; }
  }
}
