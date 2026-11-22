-- 0001: gifts, intake data, uploads, the per-gift event stream, idempotency.
-- Core data lives in real tables; only the state machine's control state is JSONB.

CREATE TABLE gifts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_hash    text NOT NULL,                 -- sha256 of the sender's session token (cookie)
    stage           text NOT NULL DEFAULT 'intake' CHECK (stage IN ('intake', 'concepts', 'building', 'published')),
    -- basics (filled by the first intake step)
    sender_name     text,
    recipient_name  text,
    nickname        text,
    relationship    text,
    occasion        text,
    language        text,
    -- state machine control state (phase, topics, pending prompt, ...); shape owned by the stage's code
    machine         jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- every question asked and the sender's answer, word for word
CREATE TABLE answers (
    id          bigserial PRIMARY KEY,
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    seq         int  NOT NULL,                     -- 0, 1, 2 ... within the gift
    slot        text NOT NULL,                     -- topic, or 'avoid'
    move        text NOT NULL,                     -- new_topic | follow_up | avoid
    question    text NOT NULL,
    options     jsonb NOT NULL DEFAULT '[]'::jsonb,
    answer      text NOT NULL,
    tapped      boolean NOT NULL DEFAULT false,
    skipped     boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (gift_id, seq)
);

-- sender's photos and voice notes
CREATE TABLE uploads (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    gift_id           uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    kind              text NOT NULL CHECK (kind IN ('photo', 'voice')),
    storage_key       text NOT NULL,               -- cleaned file (metadata removed)
    thumb_key         text,                        -- small copy for previews / vision
    mime              text NOT NULL,
    width             int,
    height            int,
    taken_at          timestamptz,                 -- read from metadata before it was removed
    caption           text,
    linked_answer_id  bigint REFERENCES answers(id) ON DELETE SET NULL,
    created_at        timestamptz NOT NULL DEFAULT now(),
    deleted_at        timestamptz
);
CREATE INDEX uploads_gift ON uploads (gift_id) WHERE deleted_at IS NULL;

-- short labels pointing at an answer or a photo; the raw answer is always kept
CREATE TABLE facts (
    id          bigserial PRIMARY KEY,
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    answer_id   bigint REFERENCES answers(id) ON DELETE CASCADE,
    upload_id   uuid REFERENCES uploads(id) ON DELETE CASCADE,
    slot        text NOT NULL,
    label       text NOT NULL,
    specific    boolean NOT NULL DEFAULT false,
    emotional   boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (answer_id IS NOT NULL OR upload_id IS NOT NULL)
);
CREATE INDEX facts_gift ON facts (gift_id);

-- per-gift event stream: what the SSE endpoint replays and follows
CREATE TABLE events (
    seq         bigserial PRIMARY KEY,
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    type        text NOT NULL,
    data        jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX events_gift_seq ON events (gift_id, seq);

-- NOTIFY carries ids only; listeners load the event row themselves. Fires on commit.
CREATE FUNCTION notify_gift_event() RETURNS trigger AS $$
BEGIN
    PERFORM pg_notify('gift_events', json_build_object('gift_id', NEW.gift_id, 'seq', NEW.seq)::text);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER events_notify AFTER INSERT ON events
    FOR EACH ROW EXECUTE FUNCTION notify_gift_event();

-- actions already applied, so a double tap or retry does nothing
CREATE TABLE idempotency_keys (
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    key         text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (gift_id, key)
);
