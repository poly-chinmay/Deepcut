-- Signing in. A browser shows a secret, and the database has only its SHA-256, so what is here opens no account.
-- As with the personal tables, the database itself shows a transaction only the rows of the person or browser it was opened for.
CREATE FUNCTION this_browser() RETURNS bytea LANGUAGE sql STABLE PARALLEL SAFE AS $$ SELECT decode(nullif(current_setting('app.browser', true), ''), 'hex') $$;
CREATE FUNCTION this_email() RETURNS text LANGUAGE sql STABLE PARALLEL SAFE AS $$ SELECT lower(nullif(current_setting('app.email', true), '')) $$;
-- 30 days without use, and 90 days in any case.
CREATE FUNCTION is_over(started_at bigint, seen_at bigint) RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT least(seen_at + 30 * 86400, started_at + 90 * 86400) <= extract(epoch FROM now()) $$;

CREATE TABLE sessions (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), hash bytea UNIQUE NOT NULL CHECK (length(hash) = 32), person uuid NOT NULL REFERENCES people ON DELETE CASCADE,
    device text NOT NULL, started_at bigint NOT NULL, seen_at bigint NOT NULL);
CREATE INDEX sessions_person ON sessions (person);
-- browser: the one that asked for the code, and the only one that can use it. Whose email it is can't be read here.
CREATE TABLE codes (browser bytea PRIMARY KEY CHECK (length(browser) = 32), salt bytea NOT NULL, hash bytea NOT NULL, tries integer NOT NULL DEFAULT 0, expires_at bigint NOT NULL);
GRANT SELECT, INSERT, DELETE, UPDATE (seen_at) ON sessions TO deepcut_api;
GRANT SELECT, INSERT, DELETE, UPDATE (tries) ON codes TO deepcut_api;
REVOKE UPDATE (email) ON people FROM deepcut_api;
-- Which version of the terms someone agreed to, and when.
ALTER TABLE people ADD COLUMN terms text, ADD COLUMN agreed_at bigint;
GRANT UPDATE (terms, agreed_at) ON people TO deepcut_api;

ALTER TABLE people ENABLE ROW LEVEL SECURITY;
ALTER TABLE people FORCE ROW LEVEL SECURITY;
ALTER TABLE sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE sessions FORCE ROW LEVEL SECURITY;
ALTER TABLE codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE codes FORCE ROW LEVEL SECURITY;
CREATE POLICY own ON sessions TO deepcut_api USING ((person = (SELECT this_person()) OR hash = (SELECT this_browser())) AND NOT is_over(started_at, seen_at)) WITH CHECK (person = (SELECT this_person()));
CREATE POLICY own ON codes TO deepcut_api USING (browser = (SELECT this_browser())) WITH CHECK (browser = (SELECT this_browser()));
CREATE POLICY own ON people TO deepcut_api USING (id = (SELECT this_person()) OR lower(email) = (SELECT this_email()) OR id = (SELECT person FROM sessions WHERE hash = this_browser()));

-- The worker's way in, and all it can do here. The owner, as whom it runs, sees only what is over.
CREATE POLICY sweep ON sessions TO CURRENT_USER USING (is_over(started_at, seen_at));
CREATE POLICY sweep ON codes TO CURRENT_USER USING (expires_at <= extract(epoch FROM now()));
CREATE FUNCTION sweep_accounts() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH s AS (DELETE FROM sessions WHERE is_over(started_at, seen_at) RETURNING 1), c AS (DELETE FROM codes WHERE expires_at <= extract(epoch FROM now()) RETURNING 1)
    SELECT (SELECT count(*) FROM s) + (SELECT count(*) FROM c) $$;
REVOKE EXECUTE ON FUNCTION sweep_accounts() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION sweep_accounts() TO deepcut_worker;
