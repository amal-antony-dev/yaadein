-- name: upsert_kit_component
INSERT INTO kit_components (ref, id, version, kind, status, card, meta, location, source, dense, sparse)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
ON CONFLICT (ref) DO UPDATE SET status = EXCLUDED.status, card = EXCLUDED.card, meta = EXCLUDED.meta,
    location = EXCLUDED.location, dense = EXCLUDED.dense, sparse = EXCLUDED.sparse, updated_at = now();

-- name: list_kit_cards
SELECT ref, card, status, aliases FROM kit_components;

-- name: list_kit_index
-- everything the search index holds (drafts and deprecated ones are filtered at search time)
SELECT ref, kind, status, card, meta, dense, sparse FROM kit_components;

-- name: count_kit_components
SELECT count(*) FROM kit_components;

-- name: set_kit_source
UPDATE kit_components SET source = $2, updated_at = now() WHERE ref = $1;

-- name: curator_candidates
-- Author attempts that passed with a judge score of at least $1
SELECT * FROM author_attempts WHERE passed AND code IS NOT NULL AND (judge->>'score')::int >= $1 ORDER BY id;

-- name: proposal_for_component
SELECT id FROM kit_proposals WHERE name = $1 AND kind = $2 LIMIT 1;

-- name: insert_proposal
INSERT INTO kit_proposals (attempt_id, name, kind, card, checks, similar_to, similarity)
VALUES ($1, $2, $3, $4, $5, $6, $7) ON CONFLICT (attempt_id) DO NOTHING RETURNING id;

-- name: get_proposal
SELECT * FROM kit_proposals WHERE id = $1;

-- name: list_proposals
SELECT p.*, a.screenshots, a.judge, a.build_id FROM kit_proposals p JOIN author_attempts a ON a.id = p.attempt_id
WHERE p.status = $1 ORDER BY p.kind, p.name;

-- name: decide_proposal
UPDATE kit_proposals SET status = $2, decided_ref = $3, note = $4, decided_at = now()
WHERE id = $1 AND status = 'pending' RETURNING id;

-- name: record_kit_uses
-- the kit components a verified (packaged) build used; idempotent
INSERT INTO kit_uses (build_id, ref) SELECT $1, unnest($2::text[]) ON CONFLICT DO NOTHING;

-- name: refresh_kit_use_counts
UPDATE kit_components k SET verified_uses = (SELECT count(*) FROM kit_uses u WHERE u.ref = k.ref), updated_at = now()
WHERE k.ref = ANY($1::text[]);

-- name: stable_ready
-- candidates used in at least $1 verified gifts
SELECT ref, verified_uses, location FROM kit_components WHERE status = 'candidate' AND verified_uses >= $1 ORDER BY ref;
