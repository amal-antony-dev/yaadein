-- name: save_concepts_machine
UPDATE gifts SET concepts_machine = $2, stage = $3, updated_at = now() WHERE id = $1;

-- name: lock_gift_wait
SELECT * FROM gifts WHERE id = $1 FOR UPDATE;

-- name: get_concept
SELECT * FROM concepts WHERE id = $1 AND gift_id = $2;

-- name: round_concepts
-- the latest version of each slot in a round
SELECT DISTINCT ON (slot) * FROM concepts WHERE gift_id = $1 AND round = $2 ORDER BY slot, version DESC, id DESC;

-- name: round_slots
SELECT slot FROM concepts WHERE gift_id = $1 AND round = $2;

-- name: lineage
SELECT * FROM concepts WHERE gift_id = $1 AND round = $2 AND slot = $3 ORDER BY version, id;

-- name: insert_concept
INSERT INTO concepts (gift_id, round, slot, version, parent_id, structure, data, checks, feedback, status)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
RETURNING *;

-- name: set_concept_status
UPDATE concepts SET status = $3 WHERE id = $1 AND gift_id = $2;

-- name: supersede_lineage
UPDATE concepts SET status = 'superseded'
WHERE gift_id = $1 AND round = $2 AND slot = $3 AND status = 'chosen';
