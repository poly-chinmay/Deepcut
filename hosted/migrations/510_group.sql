-- For hosted/group.py, which learns what should count for everyone. Only ratings and taste tests, only of people who agreed
-- (people.helps_since, 500_early.sql), and under a name that means nothing and is another one in every run.

-- As the owner, who in the cloud is no superuser, and only when it says so.
CREATE FUNCTION in_group() RETURNS boolean LANGUAGE sql STABLE PARALLEL SAFE AS $$ SELECT current_setting('app.helping', true) = 'on' $$;
CREATE POLICY helpers ON people FOR SELECT TO CURRENT_USER USING (in_group() AND helps_since IS NOT NULL);
CREATE POLICY helpers ON ratings FOR SELECT TO CURRENT_USER USING (in_group() AND person IN (SELECT id FROM people WHERE helps_since IS NOT NULL));
CREATE POLICY helpers ON tests FOR SELECT TO CURRENT_USER USING (in_group() AND person IN (SELECT id FROM people WHERE helps_since IS NOT NULL));

CREATE FUNCTION group_ratings(run text) RETURNS TABLE (person text, topic text, video text, good boolean) LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
    SELECT md5(r.person || run), r.topic, r.video, r.good FROM ratings r JOIN people p ON p.id = r.person WHERE p.helps_since IS NOT NULL AND r.topic IS NOT NULL $$;
CREATE FUNCTION group_tests(run text) RETURNS TABLE (person text, record text) LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
    SELECT md5(t.person || run), t.record FROM tests t JOIN people p ON p.id = t.person WHERE p.helps_since IS NOT NULL $$;
CREATE FUNCTION group_size() RETURNS bigint LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$ SELECT count(*) FROM people WHERE helps_since IS NOT NULL $$;
REVOKE EXECUTE ON FUNCTION group_ratings(text), group_tests(text), group_size() FROM PUBLIC;
