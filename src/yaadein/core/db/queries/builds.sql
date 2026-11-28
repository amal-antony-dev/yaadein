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
UPDATE builds SET state = $2, step = $3, status = $4, reason = $5, updated_at = now() WHERE id = $1;

-- name: insert_build_step
INSERT INTO build_steps (build_id, step, key, attempt, ok, output, issues, model, tokens, seconds)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);

-- name: list_build_steps
SELECT * FROM build_steps WHERE build_id = $1 ORDER BY id;
