// Test helpers: a D1 look-alike backed by Node's built-in SQLite, a sender that records instead of sending,
// and a clock the tests can move.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export function fakeD1() {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(fileURLToPath(new URL("../schema.sql", import.meta.url)), "utf8"));
  return {
    prepare(sql) {
      const stmt = db.prepare(sql);
      const bound = (args) => ({
        async first() { return stmt.get(...args) ?? null; },
        async all() { return { results: stmt.all(...args) }; },
        async run() { const r = stmt.run(...args); return { success: true, meta: { changes: Number(r.changes) } }; },
      });
      return { bind: (...args) => bound(args), ...bound([]) };
    },
  };
}

export class RecordingSender {
  constructor() { this.sent = []; this.fail = false; }
  async send(m) {
    if (this.fail) throw new Error("provider down");
    this.sent.push(m);
  }
  get last() { return this.sent[this.sent.length - 1]; }
}

export function clock(start = Date.parse("2027-01-05T09:00:00Z")) {
  const c = { ms: start, now: () => c.ms, advance: (ms) => { c.ms += ms; } };
  return c;
}

export const MIN = 60 * 1000, HOUR = 60 * MIN, DAY = 24 * HOUR;
export const tokenIn = (url) => new URL(url).searchParams.get("t");
