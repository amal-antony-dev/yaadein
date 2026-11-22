-- name: list_answers
SELECT * FROM answers WHERE gift_id = $1 ORDER BY seq;

-- name: insert_answer
INSERT INTO answers (gift_id, seq, slot, move, question, options, answer, tapped, skipped)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
RETURNING *;

-- name: list_facts
SELECT * FROM facts WHERE gift_id = $1 ORDER BY id;

-- name: insert_fact
INSERT INTO facts (gift_id, answer_id, upload_id, slot, label, specific, emotional)
VALUES ($1, $2, $3, $4, $5, $6, $7);

-- name: list_photos
SELECT * FROM uploads WHERE gift_id = $1 AND kind = 'photo' AND deleted_at IS NULL ORDER BY created_at;

-- name: count_photos
SELECT count(*) FROM uploads WHERE gift_id = $1 AND kind = 'photo' AND deleted_at IS NULL;

-- name: insert_upload
INSERT INTO uploads (gift_id, kind, storage_key, thumb_key, mime, width, height, taken_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
RETURNING *;

-- name: soft_delete_upload
UPDATE uploads SET deleted_at = now() WHERE id = $1 AND gift_id = $2 AND deleted_at IS NULL RETURNING id;

-- name: set_caption
UPDATE uploads SET caption = $3, linked_answer_id = $4
WHERE id = $1 AND gift_id = $2 AND deleted_at IS NULL
RETURNING id;

-- name: delete_upload_facts
DELETE FROM facts WHERE upload_id = $1;
