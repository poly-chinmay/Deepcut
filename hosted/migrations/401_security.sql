-- What a security check asked for.

-- The videos that went with a channel stay out too. Older ones don't say which channel they are from, so without this the next release,
-- which reads the saved videos again, would bring them back. channel: whose removal it was, so that allowing the channel allows them.
ALTER TABLE removed ADD COLUMN channel text;

-- So that hosted/support.py can sign everybody out, after a restore or when sessions may be known to someone. As the owner, who in the cloud
-- is no superuser, and only when it says so.
CREATE POLICY support ON sessions TO CURRENT_USER USING (current_setting('app.sign_out', true) = 'everyone');
