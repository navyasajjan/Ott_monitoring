-- D-129: a Live Run Chrome can be muted on this computer's speakers from Devices. Sound is on unless someone mutes it
-- (never muted by itself). Muting the player never stops the sound check: it reads the decoded-audio count, which
-- keeps counting while muted. Rollback: rollback/018_live_watch_sound_down.sql
ALTER TABLE live_watch ADD COLUMN muted BOOLEAN NOT NULL DEFAULT false;
