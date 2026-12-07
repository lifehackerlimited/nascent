// Follower storage. Two implementations of one small interface:
//   D1Store      Cloudflare D1 (production; schema in ../schema.sql)
//   MemoryStore  a Map (tests and local experiments)
//
// Interface (all async). A record is:
//   { email, topics: string[], pendingTopics: string[], confirmToken: string|null, unsubToken: string,
//     createdAt, confirmSentAt: string|null, confirmedAt: string|null, updatedAt }   (timestamps: ISO 8601 UTC)
//
//   get(email)                    -> record | null
//   put(record)                   -> void   (insert or replace by email)
//   findByConfirmToken(token)     -> record | null
//   findByUnsubToken(token)       -> record | null
//   remove(email)                 -> void
//   listConfirmed()               -> record[]
//   countConfirmSentSince(iso)    -> number (confirmation emails sent since then; for the daily cap)
//   purgeUnconfirmedBefore(iso)   -> number (rows deleted: never confirmed and created before then)

const fromRow = (r) => r && {
  email: r.email,
  topics: JSON.parse(r.topics || "[]"),
  pendingTopics: JSON.parse(r.pending_topics || "[]"),
  confirmToken: r.confirm_token || null,
  unsubToken: r.unsub_token,
  createdAt: r.created_at,
  confirmSentAt: r.confirm_sent_at || null,
  confirmedAt: r.confirmed_at || null,
  updatedAt: r.updated_at,
};

export class D1Store {
  constructor(db) { this.db = db; }

  async get(email) {
    return fromRow(await this.db.prepare("SELECT * FROM followers WHERE email = ?").bind(email).first());
  }

  async put(r) {
    await this.db.prepare(
      `INSERT INTO followers (email, topics, pending_topics, confirm_token, unsub_token, created_at, confirm_sent_at, confirmed_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT (email) DO UPDATE SET topics = excluded.topics, pending_topics = excluded.pending_topics,
         confirm_token = excluded.confirm_token, unsub_token = excluded.unsub_token, confirm_sent_at = excluded.confirm_sent_at,
         confirmed_at = excluded.confirmed_at, updated_at = excluded.updated_at`
    ).bind(r.email, JSON.stringify(r.topics), JSON.stringify(r.pendingTopics), r.confirmToken, r.unsubToken,
      r.createdAt, r.confirmSentAt, r.confirmedAt, r.updatedAt).run();
  }

  async findByConfirmToken(token) {
    return fromRow(await this.db.prepare("SELECT * FROM followers WHERE confirm_token = ?").bind(token).first());
  }

  async findByUnsubToken(token) {
    return fromRow(await this.db.prepare("SELECT * FROM followers WHERE unsub_token = ?").bind(token).first());
  }

  async remove(email) {
    await this.db.prepare("DELETE FROM followers WHERE email = ?").bind(email).run();
  }

  async listConfirmed() {
    const { results } = await this.db.prepare("SELECT * FROM followers WHERE confirmed_at IS NOT NULL ORDER BY email").all();
    return results.map(fromRow);
  }

  async countConfirmSentSince(iso) {
    const row = await this.db.prepare("SELECT COUNT(*) AS n FROM followers WHERE confirm_sent_at >= ?").bind(iso).first();
    return (row && row.n) || 0;
  }

  async purgeUnconfirmedBefore(iso) {
    const res = await this.db.prepare("DELETE FROM followers WHERE confirmed_at IS NULL AND created_at < ?").bind(iso).run();
    return (res.meta && res.meta.changes) || 0;
  }
}

export class MemoryStore {
  constructor() { this.rows = new Map(); }
  async get(email) { return this.#copy(this.rows.get(email)); }
  async put(r) { this.rows.set(r.email, this.#copy(r)); }
  async findByConfirmToken(t) { return this.#copy([...this.rows.values()].find((r) => t && r.confirmToken === t)); }
  async findByUnsubToken(t) { return this.#copy([...this.rows.values()].find((r) => t && r.unsubToken === t)); }
  async remove(email) { this.rows.delete(email); }
  async listConfirmed() {
    return [...this.rows.values()].filter((r) => r.confirmedAt).sort((a, b) => a.email.localeCompare(b.email)).map((r) => this.#copy(r));
  }
  async countConfirmSentSince(iso) { return [...this.rows.values()].filter((r) => r.confirmSentAt && r.confirmSentAt >= iso).length; }
  async purgeUnconfirmedBefore(iso) {
    let n = 0;
    for (const [k, r] of this.rows) if (!r.confirmedAt && r.createdAt < iso) { this.rows.delete(k); n++; }
    return n;
  }
  #copy(r) { return r ? structuredClone(r) : null; }
}
