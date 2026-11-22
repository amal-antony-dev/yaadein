-- 0005: gifts that finished intake before the concept stage existed never got a concept state,
-- so their "where will they open it?" question had no prompt id. Open the concept stage for them.
UPDATE gifts
SET concepts_machine = jsonb_build_object(
        'phase', 'target', 'target', NULL, 'vibe', NULL, 'round', 0, 'chosen_id', NULL, 'refinements', 0,
        'working', false, 'request', NULL, 'prompt_id', replace(gen_random_uuid()::text, '-', '')),
    updated_at = now()
WHERE stage = 'concepts' AND concepts_machine = '{}'::jsonb;
