-- 0004: the job queue between processes, and concept versions.

-- Postgres job queue. Workers claim with FOR UPDATE SKIP LOCKED; a NOTIFY wakes idle workers on insert.
-- A claimed job holds a lease (locked_until); if its worker dies, the job becomes claimable again.
CREATE TABLE jobs (
    id            bigserial PRIMARY KEY,
    kind          text NOT NULL,                  -- e.g. concepts.generate, concepts.refine, build
    gift_id       uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    payload       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- ids and options only, never personal content
    status        text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts      int  NOT NULL DEFAULT 0,
    max_attempts  int  NOT NULL DEFAULT 3,
    run_after     timestamptz NOT NULL DEFAULT now(),
    locked_by     text,
    locked_until  timestamptz,
    last_error    text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_claimable ON jobs (kind, run_after) WHERE status IN ('queued', 'running');

CREATE FUNCTION notify_job() RETURNS trigger AS $$
BEGIN
    PERFORM pg_notify('jobs', NEW.kind);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER jobs_notify AFTER INSERT ON jobs FOR EACH ROW EXECUTE FUNCTION notify_job();

-- Every version of every concept. A round = one set of 3 proposals; refining creates child versions.
CREATE TABLE concepts (
    id          bigserial PRIMARY KEY,
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    round       int  NOT NULL,                    -- 1, 2, 3 ... ("show me different ideas" starts a new round)
    slot        int  NOT NULL,                    -- 0..2 within the round
    version     int  NOT NULL DEFAULT 1,
    parent_id   bigint REFERENCES concepts(id) ON DELETE SET NULL,
    structure   text NOT NULL,                    -- journey | explore | grows | other
    data        jsonb NOT NULL,                   -- the concept: title, scenes, feasibility ...
    checks      jsonb NOT NULL DEFAULT '{}'::jsonb,  -- code-check issues + faithfulness judgement
    feedback    text,                             -- the sender's request that produced this version
    status      text NOT NULL DEFAULT 'proposed'
                CHECK (status IN ('proposed', 'chosen', 'superseded', 'accepted')),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX concepts_gift ON concepts (gift_id, round, slot, version);

-- the concept stage's state machine (intake keeps its own in gifts.machine)
ALTER TABLE gifts ADD COLUMN concepts_machine jsonb NOT NULL DEFAULT '{}'::jsonb;
