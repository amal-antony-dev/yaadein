-- 0012: the curator's proposals (M4). A component an Author built (author_attempts) that may join the shared kit:
-- the curator checks it and proposes it; WE approve or reject each one. Approved components are written into
-- library/kit and synced into kit_components.
CREATE TABLE kit_proposals (
    id            bigserial PRIMARY KEY,
    attempt_id    bigint NOT NULL REFERENCES author_attempts(id) ON DELETE CASCADE,
    name          text NOT NULL,                      -- the proposed kit name (kit:<kind>/<name>)
    kind          text NOT NULL,
    card          text NOT NULL,
    checks        jsonb NOT NULL DEFAULT '[]',        -- [{rule, message}]: findings for the reviewer (not blockers)
    similar_to    text,                               -- the closest kit component, if close (a new version of it?)
    similarity    real,
    status        text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_ref   text,                               -- what it became when approved: kit:prop/paper_lantern@1
    note          text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    decided_at    timestamptz
);
CREATE UNIQUE INDEX kit_proposals_attempt ON kit_proposals (attempt_id);
