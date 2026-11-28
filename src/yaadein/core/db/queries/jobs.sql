-- name: enqueue_job
INSERT INTO jobs (kind, gift_id, payload, max_attempts) VALUES ($1, $2, $3, $4) RETURNING id;

-- name: claim_job
-- next claimable job of these kinds: queued and due, or running with an expired lease (its worker died)
UPDATE jobs SET status = 'running', attempts = attempts + 1, locked_by = $2,
                locked_until = now() + make_interval(secs => $3), updated_at = now()
WHERE id = (
    SELECT id FROM jobs
    WHERE kind = ANY($1) AND attempts < max_attempts
      AND ((status = 'queued' AND run_after <= now()) OR (status = 'running' AND locked_until < now()))
    ORDER BY id
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING *;

-- name: complete_job
UPDATE jobs SET status = 'done', locked_by = NULL, locked_until = NULL, updated_at = now()
WHERE id = $1 AND locked_by = $2;

-- name: retry_job
UPDATE jobs SET status = 'queued', locked_by = NULL, locked_until = NULL, last_error = $3,
                run_after = now() + make_interval(secs => $4), updated_at = now()
WHERE id = $1 AND locked_by = $2;

-- name: fail_job
UPDATE jobs SET status = 'failed', locked_by = NULL, locked_until = NULL, last_error = $3, updated_at = now()
WHERE id = $1 AND locked_by = $2
RETURNING *;

-- name: dead_jobs
-- running jobs whose lease expired after their last allowed attempt: nobody will pick them up again
UPDATE jobs SET status = 'failed', last_error = coalesce(last_error, 'worker stopped responding'), updated_at = now()
WHERE id IN (SELECT id FROM jobs WHERE kind = ANY($1) AND status = 'running' AND locked_until < now()
             AND attempts >= max_attempts FOR UPDATE SKIP LOCKED)
RETURNING *;

-- name: renew_job_lease
-- a long job (a build) keeps its lease alive while it works; a dead worker's lease runs out and the job is retried
UPDATE jobs SET locked_until = now() + make_interval(secs => $3), updated_at = now()
WHERE id = $1 AND locked_by = $2 AND status = 'running'
RETURNING id;
