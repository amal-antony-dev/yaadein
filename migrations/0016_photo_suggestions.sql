-- 0016: what the photo reader suggests for each photo the sender adds (M5 slice 2): a caption, the told memory it
-- probably belongs to, and a plain description of what it shows. Only suggestions: the sender's own caption and link
-- stay in caption / linked_answer_id, set only when the sender confirms. NULL = not looked at (yet, or it failed).
ALTER TABLE uploads ADD COLUMN suggestion jsonb;   -- {caption, memory_seq, description, model}
