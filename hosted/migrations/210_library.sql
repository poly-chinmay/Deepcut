-- A batch of videos from the owner's computer is a job too (hosted/receive.py). It is as large as a request may be.
ALTER TABLE jobs DROP CONSTRAINT jobs_payload_check, ADD CONSTRAINT jobs_payload_check CHECK (octet_length(payload::text) <= CASE kind WHEN 'library' THEN 40000 ELSE 8000 END);

-- Who brought a video first: 'deepcut' (it came with the release, or the hosted collector), 'mac' (the owner's computer), or later 'people'
-- who share what they see. Never which person.
ALTER TABLE videos ADD COLUMN source text NOT NULL DEFAULT 'deepcut' CHECK (source IN ('deepcut', 'mac', 'people')), ADD COLUMN added_at bigint;
CREATE INDEX videos_from_people ON videos (added_at) WHERE source = 'people';
