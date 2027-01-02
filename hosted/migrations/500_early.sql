-- People who asked for early access at /early and wait to be let in. Strangers fill this in, so the api can't touch the
-- table: it may call join_early(), and arrive_early() for the email that someone has just proved to be theirs.
CREATE TABLE early (email text NOT NULL, topics text[] NOT NULL, minutes integer NOT NULL, find text NOT NULL, agreed text NOT NULL,
    at bigint NOT NULL DEFAULT extract(epoch FROM now()), let_in_at bigint);
COMMENT ON TABLE early IS 'find: the best video nobody they know has seen, in their words. agreed: the version of the privacy page. let_in_at: when they were invited.';
CREATE UNIQUE INDEX early_email ON early (lower(email));
ALTER TABLE early ENABLE ROW LEVEL SECURITY;

-- Every mail that the page caused, so that it can't use up the mail that people with an account need for their codes. Only the time of it.
CREATE TABLE early_mails (at bigint NOT NULL DEFAULT extract(epoch FROM now()), is_letter boolean NOT NULL);
CREATE INDEX early_mails_at ON early_mails (at);

CREATE FUNCTION early_mails_today(letters_only boolean) RETURNS bigint LANGUAGE sql STABLE AS $$
    SELECT count(*) FROM early_mails WHERE at > extract(epoch FROM now()) - 86400 AND (is_letter OR NOT letters_only) $$;

-- a_day: so many mails in 24 hours for everyone together. Gives whether there is room for one more, and takes it: then this email gets a code now.
-- That says nothing about this email. Without room it waits. The first answer for an email stays, so nobody can change someone else's.
CREATE FUNCTION join_early(who text, liked text[], long integer, best text, version text, a_day integer) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE has_room boolean; now_ bigint := extract(epoch FROM now()); BEGIN
    PERFORM pg_advisory_xact_lock(500);                             -- one after the other, so that the last mail isn't given twice
    has_room := a_day > early_mails_today(false);
    IF has_room THEN INSERT INTO early_mails (is_letter) VALUES (false); END IF;
    PERFORM set_config('app.email', who, true);                     -- the owner sees only this one in people
    IF EXISTS (SELECT 1 FROM people WHERE lower(email) = lower(who)) THEN RETURN has_room; END IF;
    IF (SELECT count(*) FROM early) < 5000 THEN INSERT INTO early (email, topics, minutes, find, agreed) VALUES (who, liked, long, best, version) ON CONFLICT DO NOTHING; END IF;
    UPDATE early SET let_in_at = CASE WHEN has_room THEN now_ END WHERE lower(email) = lower(who);      -- someone who comes back on a full day waits again, and is written to
    IF has_room THEN INSERT INTO invited (email) VALUES (who) ON CONFLICT (lower(email)) DO UPDATE SET at = excluded.at; END IF;
    RETURN has_room;
END $$;
-- Those who waited, the first one first, as far as today's mail goes. Half of it at most, because the other half is for who fills in the form now.
CREATE FUNCTION let_in_early(a_day integer) RETURNS SETOF text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE who text; BEGIN
    PERFORM pg_advisory_xact_lock(500);
    FOR who IN SELECT email FROM early WHERE let_in_at IS NULL ORDER BY at, email LIMIT greatest(0, least(a_day - early_mails_today(false), (a_day + 1) / 2 - early_mails_today(true))) LOOP
        UPDATE early SET let_in_at = extract(epoch FROM now()) WHERE email = who;
        INSERT INTO early_mails (is_letter) VALUES (true);
        INSERT INTO invited (email) VALUES (who) ON CONFLICT (lower(email)) DO UPDATE SET at = excluded.at;
        RETURN NEXT who;
    END LOOP;
END $$;
-- What someone said, for their new account. It leaves the list.
CREATE FUNCTION arrive_early() RETURNS TABLE (topics text[], minutes integer, find text, at bigint) LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    RETURN QUERY DELETE FROM early e WHERE lower(e.email) = this_email() RETURNING e.topics, e.minutes, e.find, e.at;
END $$;
REVOKE EXECUTE ON FUNCTION join_early(text, text[], integer, text, text, integer), arrive_early(), let_in_early(integer), early_mails_today(boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION join_early(text, text[], integer, text, text, integer), arrive_early() TO deepcut_api;
GRANT EXECUTE ON FUNCTION let_in_early(integer) TO deepcut_worker;

-- Since when someone lets Deepcut use their ratings to tune the picks for everyone. NULL: they don't. Whatever does that may use nobody else's.
ALTER TABLE people ADD COLUMN helps_since bigint;
GRANT UPDATE (helps_since) ON people TO deepcut_api;

CREATE OR REPLACE FUNCTION sweep_accounts() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH s AS (DELETE FROM sessions WHERE is_over(started_at, seen_at) RETURNING 1), c AS (DELETE FROM codes WHERE expires_at <= extract(epoch FROM now()) RETURNING 1),
        i AS (DELETE FROM invited WHERE at <= extract(epoch FROM now()) - 60 * 86400 RETURNING 1),
        e AS (DELETE FROM early WHERE at <= extract(epoch FROM now()) - 180 * 86400 RETURNING 1),
        m AS (DELETE FROM early_mails WHERE at <= extract(epoch FROM now()) - 2 * 86400)
    SELECT (SELECT count(*) FROM s) + (SELECT count(*) FROM c) + (SELECT count(*) FROM i) + (SELECT count(*) FROM e) $$;
