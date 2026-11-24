-- 0006: harness signals. Every rule break, repair, fallback, provider problem and sender signal, so the harnesses
-- can be measured and improved (DESIGN.md §8). NO personal content: rule names, topic names, counts, models only.
CREATE TABLE harness_events (
    id       bigserial PRIMARY KEY,
    at       timestamptz NOT NULL DEFAULT now(),
    stage    text NOT NULL,                -- intake | concepts | build | llm
    kind     text NOT NULL,                -- turn, regenerate, repair, chosen, rate_limited ...
    rule     text,                         -- which rule / check / reason, when there is one
    model    text,
    gift_id  uuid REFERENCES gifts(id) ON DELETE SET NULL,   -- signals outlive a deleted gift, anonymously
    details  jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX harness_events_stage_kind_at ON harness_events (stage, kind, at);
