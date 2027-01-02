-- How many people use Deepcut, and how many come back. Only totals, one row for each week, and nothing that leads back to anyone.
-- It needs nothing new about a person: the day someone last came is already in people, and the week is counted when that moves into a new one.
CREATE TABLE weeks (week date PRIMARY KEY, people bigint NOT NULL DEFAULT 0, joined bigint NOT NULL DEFAULT 0,
    back_1 bigint NOT NULL DEFAULT 0, back_4 bigint NOT NULL DEFAULT 0, back_12 bigint NOT NULL DEFAULT 0);
COMMENT ON TABLE weeks IS 'week: its Monday, UTC. people: how many used Deepcut. joined: how many made an account. back_n: how many of those also came in the nth week after.';
-- No grants: the api counts through the trigger, and the numbers are read through totals(), which hides small groups.

CREATE FUNCTION week_of(at bigint) RETURNS date LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT date_trunc('week', to_timestamp(at) AT TIME ZONE 'UTC')::date $$;

CREATE FUNCTION count_week() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE this date := week_of(NEW.seen_at); first date := week_of(NEW.created_at); after integer := (this - first) / 7;
BEGIN
    IF TG_OP = 'UPDATE' THEN IF this <= week_of(OLD.seen_at) THEN RETURN NULL; END IF; END IF;
    -- The newer week is always written first, so two people at once can't wait for each other.
    INSERT INTO weeks (week, people, joined) VALUES (this, 1, (TG_OP = 'INSERT')::int)
        ON CONFLICT (week) DO UPDATE SET people = weeks.people + 1, joined = weeks.joined + excluded.joined;
    IF after IN (1, 4, 12) THEN
        UPDATE weeks SET back_1 = back_1 + (after = 1)::int, back_4 = back_4 + (after = 4)::int, back_12 = back_12 + (after = 12)::int WHERE week = first;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER count_week AFTER INSERT OR UPDATE OF seen_at ON people FOR EACH ROW EXECUTE FUNCTION count_week();

-- What may be seen: whole weeks that are over, to the nearest 5, and nothing (NULL) for fewer than 10 people. So no number moves while
-- someone watches it, and none can be taken from another to find one person.
CREATE FUNCTION coarse(n bigint) RETURNS bigint LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$ SELECT CASE WHEN n >= 10 THEN round(n / 5.0)::bigint * 5 END $$;
CREATE FUNCTION totals() RETURNS TABLE (week date, people bigint, joined bigint, back_1 bigint, back_4 bigint, back_12 bigint)
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH today AS (SELECT week_of(extract(epoch FROM now())::bigint) AS this), every AS (SELECT d::date AS week, this FROM today, generate_series((SELECT min(week) FROM weeks), this - 7, interval '7 days') d)
    SELECT e.week, coarse(w.people), coarse(w.joined), CASE WHEN e.week + 14 <= this THEN coarse(w.back_1) END, CASE WHEN e.week + 35 <= this THEN coarse(w.back_4) END,
        CASE WHEN e.week + 91 <= this THEN coarse(w.back_12) END
    FROM every e LEFT JOIN weeks w USING (week) ORDER BY e.week DESC $$;
REVOKE EXECUTE ON FUNCTION count_week(), totals() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION totals() TO deepcut_worker;
