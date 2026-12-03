-- 0014: retrieval that learns (M4). What retrieval showed for each designed element, what the Matcher chose, and
-- how it turned out (verified when the gift is packaged; contradicted when the final play-through found a problem
-- with that element). The log holds design text, so it belongs to the build and goes with the gift. What outlives
-- the gift holds no personal content: counters per component, and per (kind, short generic phrase, component)
-- pair. Ranking reads them only when settings.retrieval_learning is on (off until the final evals).
CREATE TABLE retrieval_log (
    id            bigserial PRIMARY KEY,
    build_id      bigint NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    scene         int NOT NULL,
    element       text NOT NULL,
    kind          text NOT NULL,
    query         text NOT NULL,                     -- the element's description (design text: deleted with the gift)
    shown         jsonb NOT NULL,                    -- [{ref, rank, score}]
    chosen        text,                              -- the component the Matcher picked (fits / almost), if any
    verdict       text NOT NULL,
    outcome       text CHECK (outcome IN ('verified', 'contradicted')),
    outcome_rule  text,                              -- the finding that contradicted it
    at            timestamptz NOT NULL DEFAULT now(),
    UNIQUE (build_id, scene, element)
);

ALTER TABLE kit_components ADD COLUMN shown int NOT NULL DEFAULT 0;
ALTER TABLE kit_components ADD COLUMN chosen int NOT NULL DEFAULT 0;
ALTER TABLE kit_components ADD COLUMN contradicted int NOT NULL DEFAULT 0;
ALTER TABLE kit_components ADD COLUMN aliases text[] NOT NULL DEFAULT '{}';   -- generic phrases it was verified for

CREATE TABLE kit_pair_stats (
    kind          text NOT NULL,
    phrase        text NOT NULL,                     -- a short generic phrase ("lamp on a shelf"), leakage-checked
    ref           text NOT NULL,
    verified      int NOT NULL DEFAULT 0,
    contradicted  int NOT NULL DEFAULT 0,
    PRIMARY KEY (kind, phrase, ref)
);
