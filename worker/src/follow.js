// Follow-a-topic logic: double opt-in, one-click unsubscribe, export for the weekly digest job.
// Pure functions over an injected store, sender and clock, so everything here is unit-tested (see ../test).
import { confirmationEmail } from "./email.js";

export const LIMITS = {
  maxTopics: 20,                      // per follower
  confirmTtlMs: 7 * 24 * 3600 * 1000, // a confirmation link works for 7 days; unconfirmed addresses are deleted after that
  cooldownMs: 10 * 60 * 1000,         // at most one confirmation email per address every 10 minutes
  dailyCap: 300,                      // confirmation emails per 24 hours across everyone (stops the form being used to flood inboxes)
};

const EMAIL_RE = /^[^\s@<>"',;:\\]+@[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$/;
const TOPIC_RE = /^(?:all|topic:[a-z0-9-]{1,40}|signal:[a-z0-9-]{1,60})$/;

export class FollowError extends Error {
  constructor(status, code, message) { super(message); this.status = status; this.code = code; }
}

export function normaliseEmail(raw) {
  const email = typeof raw === "string" ? raw.trim().toLowerCase() : "";
  return email.length <= 254 && EMAIL_RE.test(email) ? email : null;
}

export function cleanTopics(raw) {
  const list = Array.isArray(raw) ? raw : [raw];
  return [...new Set(list.filter((t) => typeof t === "string" && TOPIC_RE.test(t)))];
}

export function newToken() {
  const bytes = crypto.getRandomValues(new Uint8Array(32)); // 256 bits from the platform's secure generator
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export const isToken = (t) => typeof t === "string" && /^[A-Za-z0-9_-]{43}$/.test(t);

const union = (a, b, max) => [...new Set([...a, ...b])].slice(0, max);
const iso = (ms) => new Date(ms).toISOString();

/**
 * Ask to follow topics. Always answers the same way for a valid request, whether or not the address is already
 * on the list, so the form can't be used to find out who follows what.
 * deps: { store, sender, now: () => ms, links: { confirm(token), unsubscribe(token) }, siteName, siteUrl, limits? }
 * Returns { sent: boolean } (sent = a confirmation email went out). Throws FollowError for bad input.
 */
export async function subscribe({ email: rawEmail, topics: rawTopics, honeypot }, deps) {
  const limits = { ...LIMITS, ...(deps.limits || {}) };
  if (honeypot) return { sent: false }; // a hidden field only bots fill in: accept and do nothing
  const email = normaliseEmail(rawEmail);
  if (!email) throw new FollowError(400, "bad_email", "That doesn't look like an email address.");
  const topics = cleanTopics(rawTopics);
  if (!topics.length) throw new FollowError(400, "bad_topic", "Unknown topic.");

  const now = deps.now();
  await deps.store.purgeUnconfirmedBefore(iso(now - limits.confirmTtlMs));

  const existing = await deps.store.get(email);
  const rec = existing || {
    email, topics: [], pendingTopics: [], confirmToken: null, unsubToken: newToken(),
    createdAt: iso(now), confirmSentAt: null, confirmedAt: null, updatedAt: iso(now),
  };
  const fresh = topics.filter((t) => !rec.topics.includes(t));
  if (rec.confirmedAt && !fresh.length) return { sent: false }; // already following all of these

  const room = Math.max(0, limits.maxTopics - rec.topics.length);
  rec.pendingTopics = union(rec.pendingTopics, fresh, room);
  rec.updatedAt = iso(now);
  if (!rec.pendingTopics.length && rec.confirmedAt) return { sent: false }; // at the topic limit

  const lastSent = rec.confirmSentAt ? Date.parse(rec.confirmSentAt) : 0;
  if (now - lastSent < limits.cooldownMs) { // asked again too soon: remember the topics, don't email again
    await deps.store.put(rec);
    return { sent: false };
  }
  if (await deps.store.countConfirmSentSince(iso(now - 24 * 3600 * 1000)) >= limits.dailyCap) {
    throw new FollowError(503, "busy", "We're getting a lot of sign-ups right now. Please try again tomorrow.");
  }

  const previous = { confirmToken: rec.confirmToken, confirmSentAt: rec.confirmSentAt };
  if (!rec.confirmToken || now - lastSent >= limits.confirmTtlMs) rec.confirmToken = newToken();
  rec.confirmSentAt = iso(now);
  await deps.store.put(rec);
  try {
    await deps.sender.send(confirmationEmail({
      to: email, topics: rec.pendingTopics.length ? rec.pendingTopics : rec.topics,
      confirmUrl: deps.links.confirm(rec.confirmToken), unsubscribeUrl: deps.links.unsubscribe(rec.unsubToken),
      siteName: deps.siteName, siteUrl: deps.siteUrl, company: deps.company,
    }));
  } catch (err) {
    console.error("confirmation email failed:", err && err.message); // the provider's reason, never the address
    if (existing) await deps.store.put({ ...rec, ...previous }); // let them try again straight away
    else await deps.store.remove(email);
    throw new FollowError(502, "send_failed", "We couldn't send the confirmation email. Please try again.");
  }
  return { sent: true };
}

/** The link in the confirmation email. Returns "confirmed" or "invalid" (unknown, already used or older than 7 days). */
export async function confirm(token, deps) {
  const limits = { ...LIMITS, ...(deps.limits || {}) };
  if (!isToken(token)) return "invalid";
  const rec = await deps.store.findByConfirmToken(token);
  if (!rec) return "invalid";
  const now = deps.now();
  if (!rec.confirmSentAt || now - Date.parse(rec.confirmSentAt) > limits.confirmTtlMs) return "invalid";
  rec.topics = union(rec.topics, rec.pendingTopics, limits.maxTopics);
  rec.pendingTopics = [];
  rec.confirmToken = null;
  rec.confirmedAt = rec.confirmedAt || iso(now);
  rec.updatedAt = iso(now);
  await deps.store.put(rec);
  return "confirmed";
}

/** The unsubscribe link in every email. Deletes the follower outright. Safe to call twice. */
export async function unsubscribe(token, deps) {
  if (!isToken(token)) return false;
  const rec = await deps.store.findByUnsubToken(token);
  if (!rec) return false;
  await deps.store.remove(rec.email);
  return true;
}

/** Confirmed followers for the weekly digest job (scripts/rising.py). Never includes unconfirmed addresses. */
export async function exportConfirmed(deps) {
  const rows = await deps.store.listConfirmed();
  return rows.map((r) => ({
    email: r.email, topics: r.topics, confirmed_at: r.confirmedAt, unsubscribe_url: deps.links.unsubscribe(r.unsubToken),
  }));
}

/** Compare two secrets without leaking where they differ (both are hashed first, so length doesn't leak either). */
export async function sameSecret(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || !a || !b) return false;
  const enc = new TextEncoder();
  const [ha, hb] = await Promise.all([a, b].map((s) => crypto.subtle.digest("SHA-256", enc.encode(s))));
  const x = new Uint8Array(ha), y = new Uint8Array(hb);
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}
