-- 0007: published gifts (the link a recipient opens) and unlock attempts (for rate limiting).
-- The gift's files (frozen player build, scene description, manifest, media) live in storage under
-- published/<code>/; this table holds the record, the lock and the keys. Secrets are stored hashed only.

CREATE TABLE published_gifts (
    code            text PRIMARY KEY,                  -- the link: /g/<code> (random, ~49 bits)
    gift_id         uuid REFERENCES gifts(id) ON DELETE SET NULL,   -- null for hand-built gifts (M0)
    status          text NOT NULL DEFAULT 'publishing'
                    CHECK (status IN ('publishing', 'live', 'failed', 'deleted')),
    title           text NOT NULL,                     -- shown before unlocking (public.json)
    player_version  text NOT NULL,                     -- the frozen player build this gift ships with
    edit_key_hash   text NOT NULL,                     -- sha256 of the sender's edit key
    lock_kind       text NOT NULL CHECK (lock_kind IN ('question', 'password')),
    lock_question   text,                              -- shown before unlocking ('question' only)
    lock_hint       text,
    lock_answers    jsonb NOT NULL,                    -- [{salt, hash}]: scrypt of each accepted answer, normalised
    reveal_at       timestamptz,                       -- the gift can't be opened before this time
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    published_at    timestamptz,
    CHECK (status = 'deleted' OR lock_kind <> 'question' OR lock_question IS NOT NULL)
);
CREATE INDEX published_gifts_gift ON published_gifts (gift_id);

-- every unlock attempt, for rate limiting per visitor and per gift; the client is a hash, never the address
CREATE TABLE unlock_attempts (
    id      bigserial PRIMARY KEY,
    code    text NOT NULL REFERENCES published_gifts(code) ON DELETE CASCADE,
    client  text NOT NULL,                             -- sha256 of the client address
    ok      boolean NOT NULL,
    at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX unlock_attempts_recent ON unlock_attempts (code, at);
