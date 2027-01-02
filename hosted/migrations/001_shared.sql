-- What Deepcut knows about YouTube. Nothing here says anything about a person. Same tables as server/library.py.
CREATE EXTENSION IF NOT EXISTS unaccent;
-- unaccent() itself can't be used in a generated column, because its dictionary could change.
CREATE FUNCTION plain(t text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT SET search_path = public, pg_temp
    AS $$ SELECT unaccent('unaccent', t) $$;

CREATE TABLE videos (
    n bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, id text UNIQUE NOT NULL, title text NOT NULL, channel text, channel_id text,
    views bigint, secs bigint, published_at bigint, snippet text, unit double precision,
    words tsvector GENERATED ALWAYS AS (setweight(to_tsvector('simple', plain(title)), 'A') || setweight(to_tsvector('simple', plain(coalesce(channel, ''))), 'B')
        || setweight(to_tsvector('simple', plain(coalesce(snippet, ''))), 'D')) STORED);
CREATE INDEX videos_channel ON videos (channel_id);
CREATE INDEX videos_nameless ON videos (channel) WHERE channel_id IS NULL;
CREATE INDEX videos_words ON videos USING gin (words);
CREATE TABLE searches (n bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, topic text NOT NULL, query text NOT NULL, at bigint NOT NULL, UNIQUE (topic, query));
CREATE TABLE hits (search bigint NOT NULL, video text NOT NULL, rank integer NOT NULL, PRIMARY KEY (search, video));
CREATE INDEX hits_video ON hits (video);
CREATE TABLE channels (id text PRIMARY KEY, name text, handle text, at bigint, next_at bigint NOT NULL DEFAULT 0);
CREATE INDEX channels_handle ON channels (lower(handle));
CREATE TABLE links (topic text NOT NULL, channel text NOT NULL, source text NOT NULL, PRIMARY KEY (topic, channel));
CREATE INDEX links_channel ON links (channel);
CREATE TABLE waiting (id text PRIMARY KEY, channel text NOT NULL, topic text NOT NULL, score double precision NOT NULL, at bigint NOT NULL, video text NOT NULL);
CREATE TABLE inside (video text PRIMARY KEY, at bigint NOT NULL, source text, chapters text NOT NULL);
CREATE TABLE kv (key text PRIMARY KEY, value text NOT NULL);
-- Topics that people added, without who did. wanted_at: the last day anyone opened it.
CREATE TABLE shared_topics (n bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, id text UNIQUE NOT NULL, topic text NOT NULL, wanted_at bigint NOT NULL);

GRANT SELECT ON videos, searches, hits, channels, links, inside, kv, shared_topics TO deepcut_api;
GRANT INSERT, UPDATE (wanted_at) ON shared_topics TO deepcut_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON videos, searches, hits, channels, links, waiting, inside, kv, shared_topics TO deepcut_worker;
