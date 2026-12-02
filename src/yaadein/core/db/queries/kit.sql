-- name: upsert_kit_component
INSERT INTO kit_components (ref, id, version, kind, status, card, meta, location, source, dense, sparse)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
ON CONFLICT (ref) DO UPDATE SET status = EXCLUDED.status, card = EXCLUDED.card, meta = EXCLUDED.meta,
    location = EXCLUDED.location, dense = EXCLUDED.dense, sparse = EXCLUDED.sparse, updated_at = now();

-- name: list_kit_cards
SELECT ref, card, status FROM kit_components;

-- name: list_kit_index
-- everything the search index holds (drafts and deprecated ones are filtered at search time)
SELECT ref, kind, status, card, meta, dense, sparse FROM kit_components;

-- name: count_kit_components
SELECT count(*) FROM kit_components;
