-- 0015: the change protocol (DESIGN.md §8, loop 3). Every change to a harness is atomic and tagged, with its
-- hypothesis, measured against the noise band of the unchanged harness on practice briefs, confirmed on held-out
-- ones, and approved by us. NO personal content: the leakage check refuses a change that holds any brief's people,
-- places or quotes.
CREATE TABLE harness_changes (
    id           bigserial PRIMARY KEY,
    component    text NOT NULL CHECK (component IN ('prompt', 'rule', 'lesson', 'topic_set', 'kit', 'setting')),
    target       text NOT NULL,                      -- e.g. builder/prompts/author.yaml#system, lessons.yaml#hidden
    hypothesis   text NOT NULL,                      -- what it should change, on which objective
    change       text NOT NULL,                      -- the exact text change (a diff or the new line)
    status       text NOT NULL DEFAULT 'proposed'
                 CHECK (status IN ('proposed', 'measured', 'accepted', 'rejected', 'reverted')),
    gates        jsonb,                              -- the last gate result: per objective, pass/fail and why
    note         text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz
);

-- measurements: one row per eval run of one objective (higher is better unless the objective says otherwise)
CREATE TABLE harness_measurements (
    id           bigserial PRIMARY KEY,
    change_id    bigint REFERENCES harness_changes(id) ON DELETE CASCADE,   -- null: the unchanged harness (baseline)
    split        text NOT NULL CHECK (split IN ('practice', 'held_out')),
    objective    text NOT NULL,                      -- faithfulness, variety, quality, phone, cost_tokens, ...
    value        real NOT NULL,
    run          text,                               -- the eval run it came from (results folder)
    at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX harness_measurements_change ON harness_measurements (change_id, split, objective);
