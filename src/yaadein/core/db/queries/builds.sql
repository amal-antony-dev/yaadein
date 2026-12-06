-- name: insert_build
INSERT INTO builds (gift_id, concept_id, step, state) VALUES ($1, $2, $3, $4) RETURNING *;

-- name: active_build
SELECT * FROM builds WHERE gift_id = $1 AND status IN ('running', 'needs_component');

-- name: latest_build
SELECT * FROM builds WHERE gift_id = $1 ORDER BY created_at DESC, id DESC LIMIT 1;

-- name: get_build
SELECT * FROM builds WHERE id = $1;

-- name: lock_build
SELECT * FROM builds WHERE id = $1 FOR UPDATE;

-- name: save_build
-- only the claim's holder may save ($6); with no owner ($6 NULL), only while nobody holds a live claim
UPDATE builds SET state = $2, step = $3, status = $4, reason = $5, updated_at = now()
WHERE id = $1 AND (locked_by = $6 OR ($6::text IS NULL AND (locked_until IS NULL OR locked_until < now())))
RETURNING id;

-- name: claim_build
-- take the build if nobody holds a live claim (free, released, or its holder stopped renewing)
UPDATE builds SET locked_by = $2, locked_until = now() + make_interval(secs => $3)
WHERE id = $1 AND (locked_until IS NULL OR locked_until < now())
RETURNING *;

-- name: renew_build_claim
-- still ours unless another worker took it: a late renewal (the claim had expired but nobody claimed it since)
-- keeps the build; a taken-over build has someone else's locked_by
UPDATE builds SET locked_until = now() + make_interval(secs => $3)
WHERE id = $1 AND locked_by = $2
RETURNING id;

-- name: release_build_claim
UPDATE builds SET locked_by = NULL, locked_until = NULL WHERE id = $1 AND locked_by = $2;

-- name: insert_build_step
INSERT INTO build_steps (build_id, step, key, attempt, ok, output, issues, model, tokens, seconds)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);

-- name: list_build_steps
SELECT * FROM build_steps WHERE build_id = $1 ORDER BY id;

-- name: recent_looks
-- the looks of the most recent finished gifts of OTHER senders' gifts too (style, lighting, font, palette): no personal
-- content, only theme settings; the design step steers away from repeating them (builder/variety.py)
SELECT state->'design'->'theme' AS theme FROM builds
WHERE status = 'ready' AND gift_id <> $1 AND state->'design'->'theme' IS NOT NULL
ORDER BY updated_at DESC LIMIT $2;
