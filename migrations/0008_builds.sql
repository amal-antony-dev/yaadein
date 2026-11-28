-- 0008: the builder (DESIGN.md §4.3, M3a). One build turns an accepted concept into a gift package.
-- `state` is the one build state, owned by the orchestrator (builder/state.py) and saved after every change;
-- build_steps keeps each step's raw output and issues, attempt by attempt (for repairs, resume and debugging).
-- Both hold the gift's content, so both go when the gift is deleted.

CREATE TABLE builds (
    id          bigserial PRIMARY KEY,
    gift_id     uuid NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
    concept_id  bigint NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    status      text NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'needs_component', 'ready', 'failed', 'cancelled')),
    step        text NOT NULL,                     -- the next step to run (mirrors state.step, for queries)
    state       jsonb NOT NULL,
    reason      text,                              -- why it failed or is waiting, in plain words (no personal content)
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
-- at most one build in progress per gift
CREATE UNIQUE INDEX builds_one_active ON builds (gift_id) WHERE status IN ('running', 'needs_component');
CREATE INDEX builds_gift ON builds (gift_id, created_at DESC);

CREATE TABLE build_steps (
    id          bigserial PRIMARY KEY,
    build_id    bigint NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    step        text NOT NULL,                     -- design | match | build_components | script | texts | verify ...
    key         text NOT NULL DEFAULT '',          -- which piece: a scene number, a component id; '' for the whole step
    attempt     int  NOT NULL,                     -- 1 = first try, 2+ = repairs
    ok          boolean NOT NULL,
    output      jsonb,
    issues      jsonb NOT NULL DEFAULT '[]'::jsonb,
    model       text,
    tokens      int,
    seconds     real,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX build_steps_build ON build_steps (build_id, step, key, attempt);
