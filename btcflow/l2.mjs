// Reconstruct native Hyperliquid l2 frames before handing books to the strategy.
import { inflateRawSync } from 'node:zlib';

function level(px, sz) {
  if (![px, sz].every(v => Number.isFinite(Number(v)) && Number(v) > 0)) {
    throw new Error('Invalid BTC price/size');
  }
  return {px, sz};
}

function applySide(previous, removals, updates, bid) {
  const removed = new Set(removals);
  for (const i of removed) {
    if (!Number.isInteger(i) || i < 0 || i >= previous.length) throw new Error('Invalid removal index');
  }
  const byPrice = new Map();
  previous.forEach((row, i) => {
    if (!removed.has(i)) byPrice.set(Number(row.px), row);
  });
  for (const row of updates) byPrice.set(Number(row.p), level(row.p, row.s));
  return [...byPrice.values()].sort((a,b) => bid ? b.px - a.px : a.px - b.px);
}

export class Depth {
  update(frame) {
    let next;
    if (frame.s) {
      const s = frame.s;
      next = {coin:s.coin, time:s.time, levels:s.levels.map(rows => rows.map(x => level(x.px,x.sz)))};
    } else {
      if (!this.book) throw new Error('Missing initial BTC snapshot');
      const d = frame.u ?? JSON.parse(inflateRawSync(Buffer.from(frame.c, 'base64'),
        {maxOutputLength:65536}).toString('utf8'));
      next = {coin:d.c, time:d.t, levels:this.book.levels.map((side, i) =>
        applySide(side, d.r[i], d.l[i], i === 0))};
    }
    if (next.coin !== 'BTC' || !Number.isSafeInteger(next.time) ||
        (this.book && next.time < this.book.time) || next.levels.length !== 2) {
      throw new Error('Invalid BTC book identity or time');
    }
    for (const [i, side] of next.levels.entries()) {
      if (!side.length || side.some((v,j) => j && (i === 0
          ? Number(side[j-1].px) <= Number(v.px) : Number(side[j-1].px) >= Number(v.px)))) {
        throw new Error('Invalid BTC depth');
      }
    }
    if (Number(next.levels[0][0].px) >= Number(next.levels[1][0].px)) throw new Error('Crossed BTC book');
    this.book = next;
    return next;
  }
}
