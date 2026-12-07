// The confirmation email. Topic names are built from the topic ids here, never from text the visitor typed,
// so the form can't be used to send someone a message of the sender's choosing.

const TOPIC_LABELS = {
  ai: "AI & ML", quantum: "Quantum", space: "Space", bio: "Bio & Health", energy: "Energy & Climate",
  robotics: "Robotics", security: "Security", hardware: "Chips & Hardware", software: "Software & Dev",
  materials: "Materials & Physics", education: "Education",
};

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

export function topicLabel(id) {
  if (id === "all") return "all new signals";
  const [kind, key] = id.split(":");
  if (kind === "topic") return TOPIC_LABELS[key] || key.replace(/-/g, " ");
  return `“${key.replace(/-/g, " ")}”`;
}

export function confirmationEmail({ to, topics, confirmUrl, unsubscribeUrl, siteName, siteUrl, company }) {
  const labels = topics.map(topicLabel);
  const what = labels.length > 3 ? `${labels.slice(0, 3).join(", ")} and ${labels.length - 3} more` : labels.join(", ");
  const subject = `Confirm: email me when ${labels.length === 1 ? labels[0] : "these"} signals rise`;
  const text = [
    `You (or someone using your address) asked ${siteName} to email you when signals rise for: ${what}.`,
    "", `Confirm here: ${confirmUrl}`, "",
    "You'll get one email a week at most. The link works for 7 days.",
    `Didn't ask for this? Ignore this email and we'll delete your address within 7 days, or remove it now: ${unsubscribeUrl}`,
    "", company || siteName,
  ].join("\n");
  const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(subject)}</title></head><body style="margin:0;background:#f6f6f3">
<div style="max-width:640px;margin:0 auto;padding:28px 22px;background:#ffffff">
<div style="font:700 15px -apple-system,sans-serif;letter-spacing:.04em">${esc(siteName)}</div>
<h1 style="font:500 24px Georgia,serif;color:#14161b;margin:22px 0 10px">One click to confirm</h1>
<p style="font:15px/1.55 -apple-system,Segoe UI,sans-serif;color:#4b5260">You (or someone using your address) asked ${esc(siteName)} to email you when signals rise for: <b style="color:#14161b">${esc(what)}</b>.</p>
<p style="margin:22px 0"><a href="${esc(confirmUrl)}" style="display:inline-block;padding:11px 20px;border-radius:10px;background:#4b5fe0;color:#ffffff;font:500 15px -apple-system,Segoe UI,sans-serif;text-decoration:none">Yes, email me</a></p>
<p style="font:14px/1.55 -apple-system,Segoe UI,sans-serif;color:#4b5260">You'll get one email a week at most, with what rose that week. The link works for 7 days.</p>
<p style="font:12px/1.5 -apple-system,sans-serif;color:#9097a3;margin-top:32px;border-top:1px solid #e6e6e1;padding-top:14px">Didn't ask for this? Ignore this email and we'll delete your address within 7 days, or <a href="${esc(unsubscribeUrl)}">remove it now</a>. · <a href="${esc(siteUrl)}">${esc(siteName)}</a>${company ? `<br>${esc(company)}` : ""}</p>
</div></body></html>`;
  return {
    to, subject, html, text,
    headers: { "List-Unsubscribe": `<${unsubscribeUrl}>`, "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" },
  };
}
