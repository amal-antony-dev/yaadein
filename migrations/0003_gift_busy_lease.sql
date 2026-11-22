-- 0003: a short "busy" lease per gift, held while a model call runs OUTSIDE any transaction.
-- Other actions for the gift are refused while the lease is live; an expired lease (crashed step) is ignored.
ALTER TABLE gifts
    ADD COLUMN busy_token uuid,
    ADD COLUMN busy_until timestamptz;
