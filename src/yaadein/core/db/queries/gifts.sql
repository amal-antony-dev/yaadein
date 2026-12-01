-- name: create_gift
INSERT INTO gifts (session_hash, machine) VALUES ($1, $2) RETURNING id;

-- name: gift_session_hash
SELECT session_hash FROM gifts WHERE id = $1;

-- name: load_gift_for_update
SELECT * FROM gifts WHERE id = $1 FOR UPDATE;

-- name: load_gift
SELECT * FROM gifts WHERE id = $1;

-- name: save_basics
UPDATE gifts SET sender_name = $2, recipient_name = $3, nickname = $4, relationship = $5,
                 occasion = $6, language = $7, updated_at = now()
WHERE id = $1;

-- name: save_machine
UPDATE gifts SET machine = $2, stage = $3, updated_at = now() WHERE id = $1;

-- name: claim_idempotency_key
INSERT INTO idempotency_keys (gift_id, key) VALUES ($1, $2) ON CONFLICT DO NOTHING RETURNING key;

-- name: lock_gift_nowait
SELECT * FROM gifts WHERE id = $1 FOR UPDATE NOWAIT;

-- name: idempotency_key_used
SELECT 1 FROM idempotency_keys WHERE gift_id = $1 AND key = $2;

-- name: set_busy
UPDATE gifts SET busy_token = $2, busy_until = now() + make_interval(secs => $3) WHERE id = $1;

-- name: clear_busy
UPDATE gifts SET busy_token = NULL, busy_until = NULL WHERE id = $1 AND busy_token = $2;

-- name: next_answer_seq
SELECT count(*) FROM answers WHERE gift_id = $1;

-- name: set_gift_stage
UPDATE gifts SET stage = $2, updated_at = now() WHERE id = $1;
