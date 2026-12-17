import { test } from "node:test";
import assert from "node:assert/strict";
import { handle } from "../src/index.js";
import { pickSender, ResendSender, DryRunSender } from "../src/sender.js";
import { fakeD1, RecordingSender, tokenIn } from "./helpers.mjs";

const SITE = "https://nascent.today";
const BASE = "https://follow.example";

function world() {
  const env = { DB: fakeD1(), SITE_URL: SITE, SITE_NAME: "Nascent", EXPORT_KEY: "export-secret" };
  const sender = new RecordingSender();
  const call = (path, init = {}) => handle(new Request(BASE + path, init), env, { sender });
  const post = (body, origin = SITE) => call("/subscribe", {
    method: "POST", headers: { "Content-Type": "application/json", ...(origin ? { Origin: origin } : {}) },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
  const link = (path) => sender.last.text.match(new RegExp(`${BASE}/${path}\\?t=[\\w-]+`))[0].slice(BASE.length);
  return { env, sender, call, post, link };
}

test("the whole journey: form, confirmation link, export, unsubscribe link", async () => {
  const w = world();
  let res = await w.post({ email: "ada@example.com", topics: ["signal:world-models"], website: "" });
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { ok: true });
  assert.equal(res.headers.get("Access-Control-Allow-Origin"), SITE);

  res = await w.call(w.link("confirm"));
  assert.equal(res.status, 303);
  assert.equal(res.headers.get("Location"), `${SITE}/follow/confirmed/`);

  res = await w.call("/export", { headers: { Authorization: "Bearer export-secret" } });
  const { followers } = await res.json();
  assert.equal(followers.length, 1);
  assert.equal(followers[0].email, "ada@example.com");
  assert.ok(followers[0].unsubscribe_url.startsWith(`${BASE}/unsubscribe?t=`));

  res = await w.call(new URL(followers[0].unsubscribe_url).pathname + new URL(followers[0].unsubscribe_url).search);
  assert.equal(res.status, 303);
  assert.equal(res.headers.get("Location"), `${SITE}/follow/unsubscribed/`);
  res = await w.call("/export", { headers: { Authorization: "Bearer export-secret" } });
  assert.deepEqual((await res.json()).followers, []);
});

test("the answer is identical whether or not the address is already following", async () => {
  const w = world();
  const first = await w.post({ email: "ada@example.com", topics: ["all"] });
  await w.call(w.link("confirm"));
  const again = await w.post({ email: "ada@example.com", topics: ["all"] });
  assert.equal(again.status, first.status);
  assert.equal(await again.text(), await first.text());
  assert.equal(w.sender.sent.length, 1);
});

test("mail apps can unsubscribe with a single POST (RFC 8058)", async () => {
  const w = world();
  await w.post({ email: "ada@example.com", topics: ["all"] });
  const unsub = w.link("unsubscribe");
  await w.call(w.link("confirm"));
  const res = await w.call(unsub, { method: "POST", body: "List-Unsubscribe=One-Click", headers: { "Content-Type": "application/x-www-form-urlencoded" } });
  assert.equal(res.status, 200);
  const list = await (await w.call("/export", { headers: { Authorization: "Bearer export-secret" } })).json();
  assert.deepEqual(list.followers, []);
});

test("a used, unknown or missing confirmation link goes to the 'invalid link' page", async () => {
  const w = world();
  await w.post({ email: "ada@example.com", topics: ["all"] });
  const link = w.link("confirm");
  await w.call(link);
  for (const path of [link, "/confirm?t=" + "x".repeat(43), "/confirm", "/confirm?t="]) {
    const res = await w.call(path);
    assert.equal(res.headers.get("Location"), `${SITE}/follow/invalid/`, path);
  }
});

test("an unknown unsubscribe link still lands on the 'unsubscribed' page", async () => {
  const res = await world().call("/unsubscribe?t=whatever");
  assert.equal(res.headers.get("Location"), `${SITE}/follow/unsubscribed/`);
});

test("only the site's own form may post: other origins and no origin are refused", async () => {
  const w = world();
  assert.equal((await w.post({ email: "ada@example.com", topics: ["all"] }, "https://evil.example")).status, 403);
  assert.equal((await w.post({ email: "ada@example.com", topics: ["all"] }, null)).status, 403);
  assert.equal((await w.call("/subscribe", { method: "OPTIONS", headers: { Origin: "https://evil.example" } })).status, 403);
  assert.equal(w.sender.sent.length, 0);
  const pre = await w.call("/subscribe", { method: "OPTIONS", headers: { Origin: SITE } });
  assert.equal(pre.status, 204);
  assert.equal(pre.headers.get("Access-Control-Allow-Origin"), SITE);
});

test("extra origins can be allowed for local testing", async () => {
  const w = world();
  w.env.ALLOWED_ORIGINS = "http://localhost:8000";
  assert.equal((await w.post({ email: "ada@example.com", topics: ["all"] }, "http://localhost:8000")).status, 200);
});

test("bad requests get a clear error and send nothing", async () => {
  const w = world();
  assert.equal((await w.post("not json")).status, 400);
  assert.equal((await w.post({ email: "nope", topics: ["all"] })).status, 400);
  assert.equal((await w.post({ email: "ada@example.com", topics: ["??"] })).status, 400);
  assert.equal((await w.post({ email: "ada@example.com", topics: ["all"], pad: "x".repeat(5000) })).status, 400);
  assert.equal((await w.call("/subscribe")).status, 405);
  assert.equal((await w.call("/nothing-here")).status, 404);
  assert.equal(w.sender.sent.length, 0);
});

test("the export needs the right key", async () => {
  const w = world();
  assert.equal((await w.call("/export")).status, 401);
  assert.equal((await w.call("/export", { headers: { Authorization: "Bearer wrong" } })).status, 401);
  delete w.env.EXPORT_KEY;
  assert.equal((await w.call("/export", { headers: { Authorization: "Bearer " } })).status, 401, "no key configured means no export at all");
  assert.equal((await w.call("/export", { headers: { Authorization: "Bearer undefined" } })).status, 401);
});

test("real email is only sent when FOLLOW_SEND is on AND the key and sender are set", async () => {
  const full = { FOLLOW_SEND: "on", RESEND_API_KEY: "re_test", FOLLOW_FROM: "Nascent <signals@example.com>" };
  assert.ok(pickSender(full) instanceof ResendSender);
  for (const missing of ["FOLLOW_SEND", "RESEND_API_KEY", "FOLLOW_FROM"]) {
    assert.ok(pickSender({ ...full, [missing]: "" }) instanceof DryRunSender, missing);
  }
  assert.ok(pickSender({ ...full, FOLLOW_SEND: "off" }) instanceof DryRunSender);
  assert.ok(pickSender({}) instanceof DryRunSender);
});

test("the dry-run sender logs a line without the address or the links", async () => {
  const lines = [];
  const s = new DryRunSender((l) => lines.push(l));
  await s.send({ to: "ada@example.com", subject: "Confirm", html: "<a href='https://x/confirm?t=abc'>", text: "t" });
  assert.equal(lines.length, 1);
  assert.doesNotMatch(lines[0], /ada@example\.com|confirm\?t=/);
});

test("the Resend sender posts one message with the unsubscribe headers (no network: fetch is faked)", async () => {
  const calls = [];
  const fake = async (url, init) => { calls.push({ url, init }); return new Response('{"id":"1"}', { status: 200 }); };
  const s = new ResendSender("re_test", "Nascent <signals@example.com>", fake);
  await s.send({ to: "ada@example.com", subject: "S", html: "<p>h</p>", text: "t", headers: { "List-Unsubscribe": "<https://x/u>" } });
  assert.equal(calls[0].url, "https://api.resend.com/emails");
  assert.equal(calls[0].init.headers.Authorization, "Bearer re_test");
  const body = JSON.parse(calls[0].init.body);
  assert.deepEqual(body.to, ["ada@example.com"]);
  assert.equal(body.from, "Nascent <signals@example.com>");
  assert.equal(body.headers["List-Unsubscribe"], "<https://x/u>");
  await assert.rejects(new ResendSender("k", "f", async () => new Response("no", { status: 422 })).send({ to: "a@b.co" }));
});

test("ResendSender calls fetch as a plain function, as Workers requires", async () => {
  // The platform's fetch throws "Illegal invocation" when called as a method of another object.
  function strictFetch() {
    if (this !== undefined) throw new TypeError("Illegal invocation");
    return Promise.resolve(new Response("{}", { status: 200 }));
  }
  await new ResendSender("re_test", "Nascent <signals@example.com>", strictFetch).send({ to: "a@b.co", subject: "s", html: "h", text: "t", headers: {} });
});
