-- Work that is done later, by the worker (hosted/jobs.py). Times are unix seconds of the database's clock, so all workers agree on them.
CREATE FUNCTION unix_now() RETURNS bigint LANGUAGE sql STABLE PARALLEL SAFE AS $$ SELECT extract(epoch FROM now())::bigint $$;

CREATE TABLE jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, key text, payload jsonb NOT NULL CHECK (octet_length(payload::text) <= 8000),
    state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'running', 'failed')),
    added_at bigint NOT NULL DEFAULT unix_now(),
    due_at bigint NOT NULL DEFAULT unix_now(),       -- waiting: not before this. running: after this its worker counts as dead, and another one takes it
    expires_at bigint NOT NULL,                      -- later than this it is no use to anyone
    tries_left smallint NOT NULL, error text
) WITH (autovacuum_vacuum_scale_factor = 0, autovacuum_vacuum_threshold = 1000);      -- rows come and go all the time
CREATE UNIQUE INDEX jobs_key ON jobs (kind, key) WHERE state = 'waiting';             -- only while it waits: what is asked during the work needs to be done again
CREATE INDEX jobs_due ON jobs (kind, due_at, id) WHERE state != 'failed';

-- Who does something that only one may do at a time, and until when. A lock of Postgres itself would not hold behind pgbouncer.
CREATE TABLE leases (name text PRIMARY KEY, holder text NOT NULL, until bigint NOT NULL);

-- The api can leave a job, but can't read what is in one: a payload has someone's address and code.
GRANT INSERT (kind, key, payload, expires_at, tries_left), SELECT (id, kind, key, state) ON jobs TO deepcut_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON jobs, leases TO deepcut_worker;
