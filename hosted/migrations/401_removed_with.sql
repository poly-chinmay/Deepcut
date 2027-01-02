-- The videos that went with a channel stay out too. Older ones don't say which channel they are from, so without this the next release,
-- which reads the saved videos again, would bring them back. channel: whose removal it was, so that allowing the channel allows them.
ALTER TABLE removed ADD COLUMN channel text;
