-- 0010: every attempt of the Author (M3b) at building a component, kept as training-ready data from day one
-- (docs/proposals/m3a-builder.md §6b): the brief, the code, the checks, the screenshots, the judge's verdict, and
-- whether it passed and why. Failed attempts are kept too. A component brief holds NO personal content (the
-- Matcher's briefs are checked for it), so these rows outlive the gift: build_id is cleared when the build goes.
CREATE TABLE author_attempts (
    id           bigserial PRIMARY KEY,
    build_id     bigint REFERENCES builds(id) ON DELETE SET NULL,
    component    text NOT NULL,                     -- the brief's name, e.g. "paper_lantern"
    kind         text NOT NULL,                     -- prop | fx
    attempt      int  NOT NULL,                     -- 1, 2, 3 for this component in this build
    brief        jsonb NOT NULL,                    -- the component brief, as the Author saw it
    base_ref     text,                              -- the kit component it is a new version of ("almost")
    model        text NOT NULL,
    meta         jsonb,                             -- what the Author declared: description, params, footprint, animations
    code         text,                              -- index.tsx (null if the reply had none)
    checks       jsonb NOT NULL DEFAULT '[]',       -- code checks, compile and render findings: [{rule, message}]
    screenshots  jsonb NOT NULL DEFAULT '[]',       -- storage keys (author/<id>/...)
    judge        jsonb,                             -- the vision judge: {model, pass, score, problems} or null
    passed       boolean NOT NULL,
    reason       text,                              -- why it failed, in one line
    tokens       int,
    seconds      real,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX author_attempts_component ON author_attempts (component, created_at);
CREATE INDEX author_attempts_passed ON author_attempts (passed, created_at);
