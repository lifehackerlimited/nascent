import { test } from "node:test";
import assert from "node:assert/strict";
import { D1Store, MemoryStore } from "../src/store.js";
import { subscribe, confirm, unsubscribe, exportConfirmed, newToken, isToken, normaliseEmail, cleanTopics, sameSecret, FollowError } from "../src/follow.js";
import { fakeD1, RecordingSender, clock, MIN, DAY, tokenIn } from "./helpers.mjs";

// Every behaviour test runs against both stores, so the SQL and the in-memory version can't drift apart.
const STORES = { D1Store: () => new D1Store(fakeD1()), MemoryStore: () => new MemoryStore() };

function setup(makeStore, limits) {
  const c = clock();
  const sender = new RecordingSender();
  const deps = {
    store: makeStore(), sender, now: c.now, limits,
    links: { confirm: (t) => `https://follow.example/confirm?t=${t}`, unsubscribe: (t) => `https://follow.example/unsubscribe?t=${t}` },
    siteName: "Nascent", siteUrl: "https://nascent.today", company: "Test Ltd",
  };
  const linkFrom = (m, path) => tokenIn(m.text.match(new RegExp(`https://follow\\.example/${path}\\?t=[\\w-]+`))[0]);
  return { deps, sender, c, confirmToken: (m = sender.last) => linkFrom(m, "confirm"), unsubToken: (m = sender.last) => linkFrom(m, "unsubscribe") };
}

// ------------------------------------------------------------------ tokens and input
test("tokens are 256-bit, URL-safe and never repeat", () => {
  const seen = new Set();
  for (let i = 0; i < 2000; i++) {
    const t = newToken();
    assert.match(t, /^[A-Za-z0-9_-]{43}$/);
    assert.ok(isToken(t));
    seen.add(t);
  }
  assert.equal(seen.size, 2000);
});

test("isToken rejects anything that isn't exactly a token", () => {
  for (const bad of [null, undefined, "", "abc", "a".repeat(42), "a".repeat(44), "a".repeat(42) + "!", "' OR 1=1 --", 42, ["x"]]) {
    assert.equal(isToken(bad), false, String(bad));
  }
});

test("email addresses are trimmed, lower-cased and checked", () => {
  assert.equal(normaliseEmail("  Ada@Example.COM "), "ada@example.com");
  for (const bad of ["", "ada", "ada@", "@example.com", "ada@example", "a b@example.com", "ada@exa mple.com", "ada@example.com, eve@example.com",
    "ada@example.com\nBcc: eve@example.com", "<ada@example.com>", `${"a".repeat(250)}@example.com`, null, 7, {}]) {
    assert.equal(normaliseEmail(bad), null, String(bad));
  }
});

test("only known topic shapes are accepted", () => {
  assert.deepEqual(cleanTopics(["topic:ai", "signal:world-models", "all", "topic:ai"]), ["topic:ai", "signal:world-models", "all"]);
  assert.deepEqual(cleanTopics("signal:post-quantum-cryptography"), ["signal:post-quantum-cryptography"]);
  assert.deepEqual(cleanTopics(["Topic:AI", "signal:<script>", "buy cheap pills", "topic:", 5, null, "signal:" + "x".repeat(61)]), []);
});

test("sameSecret compares secrets and refuses empty ones", async () => {
  assert.equal(await sameSecret("s3cret", "s3cret"), true);
  assert.equal(await sameSecret("s3cret", "s3creT"), false);
  assert.equal(await sameSecret("", ""), false);
  assert.equal(await sameSecret("x", undefined), false);
});

// ------------------------------------------------------------------ double opt-in and unsubscribe
for (const [name, makeStore] of Object.entries(STORES)) {
  test(`${name}: nobody is on the list until they click the link in the email`, async () => {
    const { deps, sender, confirmToken } = setup(makeStore);
    assert.deepEqual(await subscribe({ email: "Ada@Example.com", topics: ["signal:world-models"] }, deps), { sent: true });
    assert.equal(sender.sent.length, 1);
    assert.equal(sender.last.to, "ada@example.com");
    assert.deepEqual(await exportConfirmed(deps), [], "unconfirmed addresses must never be exported");

    assert.equal(await confirm(confirmToken(), deps), "confirmed");
    const list = await exportConfirmed(deps);
    assert.equal(list.length, 1);
    assert.equal(list[0].email, "ada@example.com");
    assert.deepEqual(list[0].topics, ["signal:world-models"]);
    assert.match(list[0].unsubscribe_url, /^https:\/\/follow\.example\/unsubscribe\?t=[\w-]{43}$/);
  });

  test(`${name}: a confirmation link works once`, async () => {
    const { deps, confirmToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    const t = confirmToken();
    assert.equal(await confirm(t, deps), "confirmed");
    assert.equal(await confirm(t, deps), "invalid");
    assert.equal((await exportConfirmed(deps)).length, 1, "the second click must not undo the first");
  });

  test(`${name}: wrong, malformed and expired confirmation links are refused`, async () => {
    const { deps, c, confirmToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    assert.equal(await confirm(newToken(), deps), "invalid");
    assert.equal(await confirm("", deps), "invalid");
    assert.equal(await confirm(null, deps), "invalid");
    const t = confirmToken();
    c.advance(7 * DAY + MIN);
    assert.equal(await confirm(t, deps), "invalid");
    assert.deepEqual(await exportConfirmed(deps), []);
  });

  test(`${name}: the unsubscribe token can't confirm, and the confirm token can't unsubscribe`, async () => {
    const { deps, confirmToken, unsubToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    assert.notEqual(confirmToken(), unsubToken());
    assert.equal(await confirm(unsubToken(), deps), "invalid");
    assert.equal(await unsubscribe(confirmToken(), deps), false);
    assert.ok(await deps.store.get("ada@example.com"));
  });

  test(`${name}: unsubscribing deletes the follower completely, and is safe to repeat`, async () => {
    const { deps, confirmToken, unsubToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps);
    const unsub = unsubToken();
    await confirm(confirmToken(), deps);
    assert.equal(await unsubscribe(unsub, deps), true);
    assert.equal(await deps.store.get("ada@example.com"), null);
    assert.deepEqual(await exportConfirmed(deps), []);
    assert.equal(await unsubscribe(unsub, deps), false);
    assert.equal(await unsubscribe("nonsense", deps), false);
  });

  test(`${name}: someone who never confirmed can still remove their address from the first email`, async () => {
    const { deps, unsubToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    assert.equal(await unsubscribe(unsubToken(), deps), true);
    assert.equal(await deps.store.get("ada@example.com"), null);
  });

  test(`${name}: every confirmation email carries a one-click unsubscribe header`, async () => {
    const { deps, sender } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    assert.match(sender.last.headers["List-Unsubscribe"], /^<https:\/\/follow\.example\/unsubscribe\?t=[\w-]{43}>$/);
    assert.equal(sender.last.headers["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click");
    assert.ok(sender.last.html.includes("/unsubscribe?t="));
  });

  test(`${name}: a new topic for an existing follower only counts once they confirm it`, async () => {
    const { deps, sender, c, confirmToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps);
    await confirm(confirmToken(), deps);
    c.advance(DAY);
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["signal:world-models"] }, deps), { sent: true });
    assert.deepEqual((await exportConfirmed(deps))[0].topics, ["topic:ai"], "someone else typing your address can't change what you follow");
    await confirm(confirmToken(), deps);
    assert.deepEqual((await exportConfirmed(deps))[0].topics, ["topic:ai", "signal:world-models"]);
    assert.equal(sender.sent.length, 2);
  });

  test(`${name}: following something you already follow sends nothing and gives the same answer`, async () => {
    const { deps, sender, c, confirmToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps);
    await confirm(confirmToken(), deps);
    c.advance(DAY);
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps), { sent: false });
    assert.equal(sender.sent.length, 1);
  });

  test(`${name}: asking again within 10 minutes doesn't send a second email, but the same link still works`, async () => {
    const { deps, sender, c, confirmToken } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps);
    const t = confirmToken();
    c.advance(2 * MIN);
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["topic:quantum"] }, deps), { sent: false });
    assert.equal(sender.sent.length, 1);
    c.advance(9 * MIN);
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["topic:ai"] }, deps), { sent: true });
    assert.equal(confirmToken(), t, "a resend within 7 days reuses the link, so either email works");
    await confirm(t, deps);
    assert.deepEqual((await exportConfirmed(deps))[0].topics, ["topic:ai", "topic:quantum"]);
  });

  test(`${name}: the daily cap stops the form being used to flood inboxes`, async () => {
    const { deps, sender, c } = setup(makeStore, { dailyCap: 3 });
    for (const n of [1, 2, 3]) await subscribe({ email: `p${n}@example.com`, topics: ["all"] }, deps);
    await assert.rejects(subscribe({ email: "p4@example.com", topics: ["all"] }, deps), (e) => e instanceof FollowError && e.status === 503);
    assert.equal(sender.sent.length, 3);
    assert.equal(await deps.store.get("p4@example.com"), null);
    c.advance(DAY + MIN);
    assert.deepEqual(await subscribe({ email: "p4@example.com", topics: ["all"] }, deps), { sent: true });
  });

  test(`${name}: a filled-in honeypot is accepted and ignored`, async () => {
    const { deps, sender } = setup(makeStore);
    assert.deepEqual(await subscribe({ email: "bot@example.com", topics: ["all"], honeypot: "http://spam.example" }, deps), { sent: false });
    assert.equal(sender.sent.length, 0);
    assert.equal(await deps.store.get("bot@example.com"), null);
  });

  test(`${name}: bad input is refused before anything is stored or sent`, async () => {
    const { deps, sender } = setup(makeStore);
    await assert.rejects(subscribe({ email: "not-an-email", topics: ["all"] }, deps), (e) => e.code === "bad_email");
    await assert.rejects(subscribe({ email: "ada@example.com", topics: ["drop table"] }, deps), (e) => e.code === "bad_topic");
    await assert.rejects(subscribe({ email: "ada@example.com" }, deps), (e) => e.code === "bad_topic");
    assert.equal(sender.sent.length, 0);
    assert.equal(await deps.store.get("ada@example.com"), null);
  });

  test(`${name}: if the email can't be sent, a new address isn't kept and the visitor can retry at once`, async () => {
    const { deps, sender } = setup(makeStore);
    sender.fail = true;
    await assert.rejects(subscribe({ email: "ada@example.com", topics: ["all"] }, deps), (e) => e.code === "send_failed");
    assert.equal(await deps.store.get("ada@example.com"), null);
    sender.fail = false;
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["all"] }, deps), { sent: true });
  });

  test(`${name}: addresses that never confirm are deleted after 7 days; confirmed ones are kept`, async () => {
    const { deps, c, confirmToken } = setup(makeStore);
    await subscribe({ email: "keeps@example.com", topics: ["all"] }, deps);
    await confirm(confirmToken(), deps);
    await subscribe({ email: "ghost@example.com", topics: ["all"] }, deps);
    c.advance(7 * DAY + MIN);
    await subscribe({ email: "new@example.com", topics: ["all"] }, deps); // any sign-up triggers the tidy-up
    assert.equal(await deps.store.get("ghost@example.com"), null);
    assert.ok(await deps.store.get("keeps@example.com"));
    assert.ok(await deps.store.get("new@example.com"));
  });

  test(`${name}: only email, topics, timestamps and the two tokens are stored`, async () => {
    const { deps } = setup(makeStore);
    await subscribe({ email: "ada@example.com", topics: ["all"] }, deps);
    assert.deepEqual(Object.keys(await deps.store.get("ada@example.com")).sort(),
      ["confirmSentAt", "confirmToken", "confirmedAt", "createdAt", "email", "pendingTopics", "topics", "unsubToken", "updatedAt"]);
  });

  test(`${name}: a follower can't hold more than the topic limit`, async () => {
    const { deps, c, confirmToken } = setup(makeStore, { maxTopics: 3 });
    await subscribe({ email: "ada@example.com", topics: ["topic:ai", "topic:quantum", "topic:space", "topic:bio", "topic:energy"] }, deps);
    await confirm(confirmToken(), deps);
    assert.equal((await exportConfirmed(deps))[0].topics.length, 3);
    c.advance(DAY);
    assert.deepEqual(await subscribe({ email: "ada@example.com", topics: ["topic:robotics"] }, deps), { sent: false });
  });
}

test("the confirmation email names topics from their ids, never from visitor-supplied text", async () => {
  const { deps, sender } = setup(STORES.MemoryStore);
  await subscribe({ email: "ada@example.com", topics: ["topic:ai", "signal:post-quantum-cryptography"] }, deps);
  assert.ok(sender.last.text.includes("AI & ML"));
  assert.ok(sender.last.text.includes("“post quantum cryptography”"));
  assert.ok(sender.last.html.includes("AI &amp; ML"));
  assert.doesNotMatch(sender.last.html, /<script/i);
});
