// Email sending. One interface, send(message) with message = { to, subject, html, text, headers }.
//
//   ResendSender   real email through Resend's HTTP API (the provider the digests already use).
//   DryRunSender   SENDS NOTHING. Logs one line per message (never the address or the links).
//
// pickSender() only returns the real sender when all three are set: FOLLOW_SEND = "on", RESEND_API_KEY and
// FOLLOW_FROM. Anything else is a dry run, so a half-configured deploy can't email anyone.

export class ResendSender {
  // The wrapper matters: calling the platform's fetch as a method of this object fails on Workers ("Illegal invocation").
  constructor(apiKey, from, fetchImpl = fetch) { this.apiKey = apiKey; this.from = from; this.fetch = (...args) => fetchImpl(...args); }
  async send(m) {
    const res = await this.fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { Authorization: `Bearer ${this.apiKey}`, "Content-Type": "application/json", "User-Agent": "Nascent-Follow/1.0" },
      body: JSON.stringify({ from: this.from, to: [m.to], subject: m.subject, html: m.html, text: m.text, headers: m.headers }),
    });
    if (!res.ok) throw new Error(`Resend answered ${res.status}: ${(await res.text().catch(() => "")).slice(0, 300)}`);
  }
}

export class DryRunSender {
  constructor(log = console.log) { this.log = log; this.count = 0; }
  async send(m) {
    this.count++;
    this.log(`[dry run] would send "${m.subject}" to 1 address (FOLLOW_SEND is not "on")`);
  }
}

export function pickSender(env, fetchImpl) {
  if (env.FOLLOW_SEND === "on" && env.RESEND_API_KEY && env.FOLLOW_FROM) {
    return new ResendSender(env.RESEND_API_KEY, env.FOLLOW_FROM, fetchImpl);
  }
  return new DryRunSender();
}
