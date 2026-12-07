// Nascent follow-a-topic endpoint (Cloudflare Worker).
//
//   POST /subscribe      { email, topics: ["topic:ai" | "signal:<slug>" | "all"], website: "" }  from the site's form
//   GET  /confirm?t=     the link in the confirmation email  -> redirects to <site>/follow/confirmed/
//   GET  /unsubscribe?t= the link in every email             -> redirects to <site>/follow/unsubscribed/
//   POST /unsubscribe?t= one-click unsubscribe from mail apps (RFC 8058)
//   GET  /export         confirmed followers, for the weekly digest job (needs "Authorization: Bearer <EXPORT_KEY>")
//
// Settings (wrangler.toml [vars], or secrets with `wrangler secret put`):
//   SITE_URL          https://nascent.today   where the thank-you pages live; also the only origin allowed to post the form
//   ALLOWED_ORIGINS   optional, comma-separated extra origins for the form (e.g. http://localhost:8000 when testing)
//   SITE_NAME         Nascent
//   COMPANY_LINE      optional sender name and address shown at the bottom of the confirmation email
//   FOLLOW_SEND       "on" to send real email. Anything else: dry run, nothing is sent.
//   FOLLOW_FROM       e.g. "Nascent <signals@nascent.today>" (a sender on a domain verified in Resend)
//   RESEND_API_KEY    secret
//   EXPORT_KEY        secret; the digest job uses it to read the list
import { D1Store } from "./store.js";
import { pickSender } from "./sender.js";
import { subscribe, confirm, unsubscribe, exportConfirmed, sameSecret, FollowError, LIMITS } from "./follow.js";

const json = (body, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", ...headers } });
const redirect = (url) => new Response(null, { status: 303, headers: { Location: url, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" } });

function allowedOrigins(env) {
  const list = [env.SITE_URL, ...(env.ALLOWED_ORIGINS || "").split(",")].map((s) => (s || "").trim()).filter(Boolean);
  return new Set(list.map((u) => { try { return new URL(u).origin; } catch { return ""; } }).filter(Boolean));
}

export function makeDeps(env, request, overrides = {}) {
  const self = new URL(request.url).origin;
  return {
    store: new D1Store(env.DB),
    sender: pickSender(env),
    now: () => Date.now(),
    links: {
      confirm: (t) => `${self}/confirm?t=${t}`,
      unsubscribe: (t) => `${self}/unsubscribe?t=${t}`,
    },
    siteName: env.SITE_NAME || "Nascent",
    siteUrl: (env.SITE_URL || "").replace(/\/+$/, ""),
    company: env.COMPANY_LINE || "",
    ...overrides,
  };
}

export async function handle(request, env, overrides = {}) {
  const url = new URL(request.url);
  const deps = makeDeps(env, request, overrides);
  const site = deps.siteUrl;
  const origin = request.headers.get("Origin");
  const cors = origin && allowedOrigins(env).has(origin)
    ? { "Access-Control-Allow-Origin": origin, Vary: "Origin" } : null;

  if (url.pathname === "/subscribe") {
    if (request.method === "OPTIONS") {
      if (!cors) return new Response(null, { status: 403 });
      return new Response(null, { status: 204, headers: { ...cors, "Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Max-Age": "86400" } });
    }
    if (request.method !== "POST") return json({ ok: false, error: "method" }, 405, { Allow: "POST, OPTIONS" });
    if (!cors) return json({ ok: false, error: "origin" }, 403); // only the site's own form may post here
    let body;
    try {
      const raw = await request.text();
      if (raw.length > 4000) throw new Error("too big");
      body = JSON.parse(raw);
    } catch {
      return json({ ok: false, error: "bad_request" }, 400, cors);
    }
    try {
      await subscribe({ email: body.email, topics: body.topics, honeypot: body.website }, deps);
      return json({ ok: true }, 200, cors); // the same answer whether or not an email was sent
    } catch (err) {
      if (err instanceof FollowError) return json({ ok: false, error: err.code, message: err.message }, err.status, cors);
      console.error("subscribe failed:", err && err.message);
      return json({ ok: false, error: "server" }, 500, cors);
    }
  }

  if (url.pathname === "/confirm" && request.method === "GET") {
    const result = await confirm(url.searchParams.get("t"), deps);
    return redirect(`${site}/follow/${result === "confirmed" ? "confirmed" : "invalid"}/`);
  }

  if (url.pathname === "/unsubscribe" && (request.method === "GET" || request.method === "POST")) {
    await unsubscribe(url.searchParams.get("t"), deps);
    // Same answer for an unknown link, so clicking twice still says "unsubscribed".
    return request.method === "POST" ? new Response("Unsubscribed.\n", { status: 200, headers: { "Cache-Control": "no-store" } })
      : redirect(`${site}/follow/unsubscribed/`);
  }

  if (url.pathname === "/export" && request.method === "GET") {
    const auth = request.headers.get("Authorization") || "";
    if (!(await sameSecret(auth.replace(/^Bearer\s+/i, ""), env.EXPORT_KEY))) return json({ ok: false, error: "unauthorised" }, 401);
    return json({ followers: await exportConfirmed(deps) });
  }

  if (url.pathname === "/") return new Response("Nascent follow endpoint.\n", { headers: { "Content-Type": "text/plain" } });
  return json({ ok: false, error: "not_found" }, 404);
}

export default {
  fetch: (request, env) => handle(request, env),
  // Daily tidy-up: delete addresses that never clicked the confirmation link within 7 days.
  async scheduled(_event, env) {
    const n = await new D1Store(env.DB).purgeUnconfirmedBefore(new Date(Date.now() - LIMITS.confirmTtlMs).toISOString());
    console.log(`Removed ${n} unconfirmed address(es).`);
  },
};
