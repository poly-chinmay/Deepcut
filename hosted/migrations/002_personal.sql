-- What people told Deepcut. Every table names its person, and the database itself shows a transaction only the rows of the
-- person it was opened for (app.person, set by db.py). Without one it shows nothing.
CREATE TABLE people (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text NOT NULL, created_at bigint NOT NULL, seen_at bigint NOT NULL);
CREATE UNIQUE INDEX people_email ON people (lower(email));
GRANT SELECT, INSERT, DELETE, UPDATE (email, seen_at) ON people TO deepcut_api;

CREATE FUNCTION this_person() RETURNS uuid LANGUAGE sql STABLE PARALLEL SAFE AS $$ SELECT nullif(current_setting('app.person', true), '')::uuid $$;

-- person comes last, and fills itself in, so the statements of server/library.py work here as they are.
CREATE TABLE ratings (video text NOT NULL, topic text, good boolean NOT NULL, at bigint NOT NULL, rowid bigint GENERATED ALWAYS AS IDENTITY,
    person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, video));
CREATE TABLE saved (n bigint GENERATED ALWAYS AS IDENTITY, video text NOT NULL, at bigint NOT NULL,
    person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, video));
CREATE TABLE watched (LIKE saved INCLUDING ALL, FOREIGN KEY (person) REFERENCES people ON DELETE CASCADE);
CREATE TABLE started (LIKE saved INCLUDING ALL, FOREIGN KEY (person) REFERENCES people ON DELETE CASCADE);
CREATE TABLE shown (video text NOT NULL, day integer NOT NULL, person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, video, day));
CREATE TABLE rules (channel text NOT NULL, rule text NOT NULL CHECK (rule IN ('follow', 'block')), name text,
    person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, channel));
CREATE TABLE tests (n bigint GENERATED ALWAYS AS IDENTITY, id text UNIQUE NOT NULL, record text NOT NULL,
    person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, n));
CREATE TABLE personal_kv (key text NOT NULL, value text NOT NULL, person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, key));
CREATE TABLE my_topics (n bigint GENERATED ALWAYS AS IDENTITY, topic text NOT NULL REFERENCES shared_topics (id), name text NOT NULL,
    person uuid NOT NULL DEFAULT this_person() REFERENCES people ON DELETE CASCADE, PRIMARY KEY (person, topic));

DO $$ DECLARE t text; BEGIN
    FOREACH t IN ARRAY ARRAY['ratings', 'saved', 'watched', 'started', 'shown', 'rules', 'tests', 'personal_kv', 'my_topics'] LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY own ON %I USING (person = (SELECT this_person())) WITH CHECK (person = (SELECT this_person()))', t);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO deepcut_api', t);
    END LOOP;
END $$;
