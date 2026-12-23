-- Migration: 20261223_112824_settings_profile
-- Generated: 2026-12-23T11:28:24.498089+00:00

ALTER TABLE settings ADD COLUMN IF NOT EXISTS profile JSONB NOT NULL DEFAULT '{}'::jsonb;
