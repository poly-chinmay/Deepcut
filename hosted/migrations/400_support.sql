-- What running Deepcut for people needs: accounts that stay deleted, videos that stay removed, and a trial by invitation.

-- Accounts that were deleted, by an id that means nothing any more. A backup that is put back still has these people in it, and ops/restore.sh
-- deletes them again. Backups live 7 days, so 30 are enough.
CREATE TABLE erased (id uuid PRIMARY KEY, at bigint NOT NULL DEFAULT extract(epoch FROM now()));
CREATE FUNCTION remember_erased() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    DELETE FROM erased WHERE at < extract(epoch FROM now()) - 30 * 86400;
    INSERT INTO erased (id) VALUES (old.id) ON CONFLICT DO NOTHING;
    RETURN NULL;
END $$;
CREATE TRIGGER erased AFTER DELETE ON people FOR EACH ROW EXECUTE FUNCTION remember_erased();
-- So that hosted/support.py can delete an account. As the owner, and only the one whose email or id it names.
CREATE POLICY support ON people TO CURRENT_USER USING (lower(email) = (SELECT this_email()) OR id = (SELECT this_person()));

-- Videos and channels that someone with the right to it wanted out. The database itself keeps them out, whichever way they would come back.
CREATE TABLE removed (id text PRIMARY KEY, at bigint NOT NULL DEFAULT extract(epoch FROM now()));
CREATE FUNCTION keep_out() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    IF EXISTS (SELECT 1 FROM removed WHERE id IN (to_jsonb(new) ->> 'id', to_jsonb(new) ->> 'channel_id', to_jsonb(new) ->> 'channel')) THEN RETURN NULL; END IF;
    RETURN new;
END $$;
CREATE TRIGGER keep_out BEFORE INSERT ON videos FOR EACH ROW EXECUTE FUNCTION keep_out();
CREATE TRIGGER keep_out BEFORE INSERT ON channels FOR EACH ROW EXECUTE FUNCTION keep_out();
CREATE TRIGGER keep_out BEFORE INSERT ON links FOR EACH ROW EXECUTE FUNCTION keep_out();
CREATE TRIGGER keep_out BEFORE INSERT ON waiting FOR EACH ROW EXECUTE FUNCTION keep_out();
-- A video whose channel only becomes known later.
CREATE FUNCTION put_out() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$ BEGIN
    DELETE FROM videos WHERE n = new.n AND EXISTS (SELECT 1 FROM removed WHERE id = new.channel_id);
    RETURN NULL;
END $$;
CREATE TRIGGER put_out AFTER UPDATE OF channel_id ON videos FOR EACH ROW WHEN (new.channel_id IS DISTINCT FROM old.channel_id) EXECUTE FUNCTION put_out();

-- Who may make an account while SIGN_UP is "invited". An invitation goes when it is used, and after 60 days.
CREATE TABLE invited (email text NOT NULL, at bigint NOT NULL DEFAULT extract(epoch FROM now()));
CREATE UNIQUE INDEX invited_email ON invited (lower(email));
ALTER TABLE invited ENABLE ROW LEVEL SECURITY;
CREATE POLICY own ON invited TO deepcut_api USING (lower(email) = (SELECT this_email()) AND at > extract(epoch FROM now()) - 60 * 86400);
GRANT SELECT, DELETE ON invited TO deepcut_api;
CREATE OR REPLACE FUNCTION sweep_accounts() RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH s AS (DELETE FROM sessions WHERE is_over(started_at, seen_at) RETURNING 1), c AS (DELETE FROM codes WHERE expires_at <= extract(epoch FROM now()) RETURNING 1),
        i AS (DELETE FROM invited WHERE at <= extract(epoch FROM now()) - 60 * 86400 RETURNING 1)
    SELECT (SELECT count(*) FROM s) + (SELECT count(*) FROM c) + (SELECT count(*) FROM i) $$;
