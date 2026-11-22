-- 0002: photo dates from phone metadata have no time zone ("2020:01:05 18:30:00" is the phone's local time).
-- Storing them as timestamptz shifted them by the server's offset. Keep them as plain local timestamps.
ALTER TABLE uploads ALTER COLUMN taken_at TYPE timestamp USING (taken_at AT TIME ZONE current_setting('TimeZone'));
