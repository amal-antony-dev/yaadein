-- 0011: the scene kit as data (M4). Postgres is the source of truth for every component version: its card (the
-- text retrieval matches against), its metadata (component.json), where its files are, where it came from, its
-- stats, and its card's vectors, so the search index (Qdrant, rebuilt per process) never needs re-embedding.
-- Cards hold no personal content: seed components are generic, and gift components pass the curator first.
CREATE TABLE kit_components (
    ref          text PRIMARY KEY,                  -- kit:prop/snack_packet@1
    id           text NOT NULL,                     -- kit:prop/snack_packet
    version      text NOT NULL,
    kind         text NOT NULL CHECK (kind IN ('env', 'prop', 'fx', 'cam', 'text', 'transition', 'music')),
    status       text NOT NULL CHECK (status IN ('draft', 'candidate', 'stable', 'deprecated')),
    card         text NOT NULL,
    meta         jsonb NOT NULL,                    -- the component.json
    location     text NOT NULL,                     -- repo:library/kit/... or storage:kit/...
    source       jsonb NOT NULL DEFAULT '{}',       -- {"seed": true} or {"build_id", "attempt_id", "from": "gift:..."}
    dense        real[] NOT NULL,                   -- the card's dense vector
    sparse       jsonb NOT NULL,                    -- the card's sparse (BM25) vector: {indices, values}
    uses         int NOT NULL DEFAULT 0,            -- gifts that used it
    verified_uses int NOT NULL DEFAULT 0,           -- of those, gifts that passed verification
    judge_score  real,                              -- the Author's judge, for components made by an Author
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX kit_components_kind_status ON kit_components (kind, status);
