// Small rules of the page, without any screen or network, so that they can be tested alone.

/** Movement leaves at once, then at most once every `gap` ms: never slower than the screen, never lost. */
export class Movement {
  constructor(send, gap = 8, clock = () => performance.now(), later = (run, wait) => setTimeout(run, wait)) { // a browser refuses setTimeout called on another object
    this.send = send; this.gap = gap; this.clock = clock; this.later = later;
    this.x = this.y = 0; this.last = -Infinity; this.waiting = false;
  }

  add(x, y) {
    this.x += x; this.y += y;
    const wait = this.last + this.gap - this.clock();
    if (wait <= 0) this.flush();
    else if (!this.waiting) { this.waiting = true; this.later(() => { this.waiting = false; this.flush(); }, wait); }
  }

  /** What the link refuses stays for the next time; the part of a point that cannot be sent too. */
  flush() {
    const x = Math.trunc(this.x), y = Math.trunc(this.y);
    if (!x && !y) return;
    this.last = this.clock();
    if (this.send(x, y) === false) return;
    this.x -= x; this.y -= y;
  }
}

/** Tells when a link that answers every second has gone silent: a browser alone notices after 20 seconds or more. */
/** How long to wait before another try of the direct link: at once after a cut, then less and less often. */
export class Pauses {
  constructor() { this.tries = 0; }

  worked() { this.tries = 0; }
  next() { return [500, 30_000, 60_000, 120_000, 300_000][Math.min(this.tries++, 4)]; }
}

export class Silence {
  constructor(limit = 3000, clock = () => performance.now()) { this.limit = limit; this.clock = clock; this.began = this.heard = null; }

  hear() { this.heard = this.clock(); }
  /** After opening everything again: the new link has the same time to answer. */
  restart() { this.began = this.clock(); }
  /** Before the first answer there is nothing to lose: the space may still be starting. */
  get lost() { return this.heard !== null && this.clock() - Math.max(this.heard, this.began ?? -Infinity) > this.limit; }
}

/** When to play each piece of sound: as little ahead as the link allows, from 20 to 80 ms. */
export class SoundLine {
  constructor(least = 0.02, most = 0.08) { this.least = least; this.most = most; this.ahead = 0.04; this.next = 0; this.calm = 0; }

  /** Returns the time to play this piece, or null to skip it: sound must not fall behind the picture. */
  place(now, length) {
    if (this.next === 0) this.next = now + this.ahead;
    else if (this.next < now) { // came too late: a hole was heard
      this.ahead = Math.min(this.most, this.ahead + 0.02); this.calm = 0; this.next = now + this.ahead;
    } else if (this.next > now + this.ahead + 0.06) return null;
    else if ((this.calm += length) > 20) { this.calm = 0; this.ahead = Math.max(this.least, this.ahead - 0.01); }
    const at = this.next;
    this.next += length;
    return at;
  }
}
