-- 0013: which kit components each verified gift used (M4). Written when a build is packaged (it has passed
-- verification); one row per build and component, so a re-run step never counts twice. A candidate component
-- becomes stable (with our approval) after enough verified uses (curator: stable / promote).
CREATE TABLE kit_uses (
    build_id   bigint NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    ref        text NOT NULL,                       -- kit:prop/snack_packet@1 (kit components only)
    at         timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (build_id, ref)
);
CREATE INDEX kit_uses_ref ON kit_uses (ref);
