-- name: insert_event
INSERT INTO events (gift_id, type, data) VALUES ($1, $2, $3) RETURNING seq;

-- name: events_after
SELECT seq, type, data FROM events WHERE gift_id = $1 AND seq > $2 ORDER BY seq;

-- name: event_by_seq
SELECT seq, gift_id, type, data FROM events WHERE seq = $1;

-- name: last_event_seq
SELECT coalesce(max(seq), 0) FROM events WHERE gift_id = $1;
