-- Migration: 20261226_163251_outcome_statuses
-- Generated: 2026-12-26T16:32:51.618117+00:00

ALTER TABLE jobs DROP CONSTRAINT IF EXISTS ck_jobs_status;

ALTER TABLE jobs ADD CONSTRAINT ck_jobs_status CHECK (status IN ('new', 'filtered_out', 'scored', 'sent', 'skipped', 'saved', 'applied', 'hr_call', 'interview', 'offer', 'rejected', 'no_response', 'expired'));
