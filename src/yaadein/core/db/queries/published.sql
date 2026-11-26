-- name: insert_published
INSERT INTO published_gifts (code, gift_id, title, player_version, edit_key_hash, lock_kind, lock_question, lock_hint,
                             lock_answers, reveal_at)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10);

-- name: mark_published_live
UPDATE published_gifts SET status = 'live', published_at = now(), updated_at = now() WHERE code = $1;

-- name: delete_published_record
DELETE FROM published_gifts WHERE code = $1;

-- name: load_published
SELECT * FROM published_gifts WHERE code = $1;

-- name: lock_published
SELECT * FROM published_gifts WHERE code = $1 FOR UPDATE;

-- name: touch_published
UPDATE published_gifts SET updated_at = now() WHERE code = $1;

-- name: tombstone_published
-- the sender deleted the gift: keep the code (never reused) but nothing personal
UPDATE published_gifts SET status = 'deleted', title = '', lock_question = NULL, lock_hint = NULL,
                           lock_answers = '[]'::jsonb, edit_key_hash = '', updated_at = now()
WHERE code = $1;

-- name: record_unlock_attempt
INSERT INTO unlock_attempts (code, client, ok) VALUES ($1, $2, $3);

-- name: recent_unlock_failures
-- failed attempts in the window: by this client, and by everyone (a spread-out guessing attack)
SELECT count(*) FILTER (WHERE client = $2) AS by_client, count(*) AS by_all
FROM unlock_attempts
WHERE code = $1 AND NOT ok AND at > now() - make_interval(secs => $3);
