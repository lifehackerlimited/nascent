// Follow a topic by email: sends the one-field form to the follow endpoint (worker/ in the repository).
// Only loaded on pages that have a follow form, which only exist when follow.endpoint is set in config.json.
// Nothing is stored in the browser and the address is sent nowhere else.
"use strict";
(function () {
  const endpoint = (window.NASCENT_CONFIG || {}).follow;
  if (!endpoint) return;
  for (const form of document.querySelectorAll("form[data-follow]")) {
    const status = form.querySelector(".follow-status");
    const button = form.querySelector("button[type=submit]");
    const say = (text, kind) => {
      status.textContent = text;
      status.className = "follow-status" + (kind ? " is-" + kind : "");
      status.hidden = false;
    };
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const email = form.elements.email.value.trim();
      if (!form.elements.email.checkValidity() || !email) {
        say("Please enter your email address.", "error");
        form.elements.email.focus();
        return;
      }
      button.disabled = true;
      say("Sending…");
      try {
        const res = await fetch(endpoint + "/subscribe", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email, topics: [form.dataset.topic], website: form.elements.website.value }),
          credentials: "omit",
          referrerPolicy: "no-referrer",
        });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.ok) {
          form.querySelector(".follow-row").hidden = true;
          form.querySelector(".follow-note").hidden = true;
          say("Check your inbox. Click the link in our email to confirm, and you're following. It can take a minute, and may land in spam.", "ok");
          return;
        }
        say(data.message || "That didn't work. Please try again in a moment.", "error");
      } catch {
        say("We couldn't reach the sign-up service. Please check your connection and try again.", "error");
      }
      button.disabled = false;
    });
  }
})();
