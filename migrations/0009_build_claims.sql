-- 0009: a build is run by whichever worker holds its claim (replaces the advisory lock, which held a database
-- connection for the whole build). The claim expires unless renewed; a dead worker's build is free again within
-- minutes, and every save checks the claim, so a worker that lost it can't overwrite the new owner's work.
ALTER TABLE builds ADD COLUMN locked_by text;
ALTER TABLE builds ADD COLUMN locked_until timestamptz;
