-- Nascent "follow a topic" list (Cloudflare D1 / SQLite).
-- This is everything stored about a follower: email, topics, timestamps and the two link tokens.
-- No name, no IP address, no browser details.
CREATE TABLE IF NOT EXISTS followers (
  email           TEXT PRIMARY KEY,            -- lower-cased
  topics          TEXT NOT NULL DEFAULT '[]',  -- confirmed topics, JSON array, e.g. ["topic:ai","signal:world-models"]
  pending_topics  TEXT NOT NULL DEFAULT '[]',  -- asked for but not yet confirmed by email
  confirm_token   TEXT,                        -- in the confirmation link; cleared once used
  unsub_token     TEXT NOT NULL,               -- in the unsubscribe link of every email
  created_at      TEXT NOT NULL,               -- ISO 8601, UTC
  confirm_sent_at TEXT,                        -- when the last confirmation email went out
  confirmed_at    TEXT,                        -- NULL until the link in the email is clicked
  updated_at      TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS followers_confirm_token ON followers (confirm_token) WHERE confirm_token IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS followers_unsub_token ON followers (unsub_token);
