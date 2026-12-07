-- The migration's audit and progress tables, in the registry's database but in a
-- schema of their own. migrate.py creates them when they are missing and it may;
-- otherwise a DBA runs this file once and grants the migration's user
-- USAGE on the schema and SELECT, INSERT, UPDATE, DELETE on its tables.
-- Running it again is safe: it also brings tables made by an earlier version up to date.
-- They hold personal data (ids, names in error messages, values left out): give
-- them the same access rules as the register tables.
CREATE SCHEMA IF NOT EXISTS migration;

-- One row per execution of migrate.py that can write (a dry run writes nothing here)
CREATE TABLE IF NOT EXISTS migration.run (
  run_id       text PRIMARY KEY,          -- the run's folder name
  mode         text NOT NULL,             -- load, sql-file, finalize
  arguments    text,
  source_uuid  text,                      -- Odoo's database.uuid
  status       text NOT NULL,             -- see run_status below
  host         text,
  started_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  finished_at  timestamptz,
  counts       jsonb,
  error        text
);

-- How far each household (or farmer in none) got: what a rerun resumes from
CREATE TABLE IF NOT EXISTS migration.household_progress (
  household_key       text PRIMARY KEY,   -- household-<lowest Odoo group id> or solo-<Odoo partner id>
  status              text NOT NULL,      -- see household_progress_status below
  farmer_ids          bigint[],
  fingerprint         jsonb,              -- of farmer profile's values as they are in the registry
  fingerprint_version integer,
  seen_fingerprint    jsonb,              -- of its values when last seen
  adopted             boolean NOT NULL DEFAULT false,  -- loaded before these tables existed
  attempts            integer NOT NULL DEFAULT 0,
  error_class         text,
  error               text,
  first_run_id        text NOT NULL,
  last_run_id         text NOT NULL,
  updated_at          timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS household_progress_status ON migration.household_progress (status);

-- Every record that is in: its id in farmer profile (Odoo) and its id in the registry.
-- A farmer in no household is given one: those two records (solo_household, solo_member)
-- are in no Odoo table, and odoo_id is the farmer's. A member's odoo_id is the membership's.
CREATE TABLE IF NOT EXISTS migration.migrated_record (
  kind           text NOT NULL CHECK (kind IN ('farmer', 'household', 'member', 'phone', 'land', 'crop',
                                               'solo_household', 'solo_member')),
  odoo_id        bigint NOT NULL,
  gen2_id        text NOT NULL UNIQUE,    -- internal_record_id in the registry
  household_key  text NOT NULL,           -- the household it belongs to now
  PRIMARY KEY (kind, odoo_id)
);
-- Livestock, farm inputs and membership details (a farmer's answers: odoo_id is the farmer's) are migrated too
ALTER TABLE migration.migrated_record DROP CONSTRAINT IF EXISTS migrated_record_kind_check;
ALTER TABLE migration.migrated_record ADD CONSTRAINT migrated_record_kind_check CHECK (kind IN (
  'farmer', 'household', 'member', 'phone', 'land', 'crop', 'livestock', 'farm_inputs', 'membership', 'solo_household', 'solo_member'));
-- orphaned: its household was updated, and no longer has it. Set inactive at the end of a
-- complete --all run, unless another household has it by then.
ALTER TABLE migration.migrated_record ADD COLUMN IF NOT EXISTS orphaned boolean NOT NULL DEFAULT false;
-- The run that set it INACTIVE because farmer profile no longer has it, or KEPT when a
-- person decided to keep it as it is in the registry (migrate.py --resolve).
ALTER TABLE migration.migrated_record ADD COLUMN IF NOT EXISTS removed_run_id text;
-- When a person had farmer profile written over the registry's edits of this household (migrate.py
-- --overwrite): edits in the registry before then no longer make it a conflict.
ALTER TABLE migration.household_progress ADD COLUMN IF NOT EXISTS edits_accepted_at timestamptz;
CREATE INDEX IF NOT EXISTS migrated_record_household ON migration.migrated_record (household_key);

-- Every problem, once, with whether it is still there
CREATE TABLE IF NOT EXISTS migration.issue (
  issue_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  household_key  text NOT NULL,
  severity       text NOT NULL,           -- failed, conflict, changed, skipped, dropped, check
  entity         text NOT NULL,
  odoo_id        text NOT NULL DEFAULT '',
  field          text NOT NULL DEFAULT '',
  value          text NOT NULL DEFAULT '',
  reason         text NOT NULL,
  status         text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'RESOLVED')),
  first_run_id   text NOT NULL,
  last_run_id    text NOT NULL,
  first_seen     timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_seen      timestamptz NOT NULL DEFAULT clock_timestamp(),
  resolved_at    timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS issue_once ON migration.issue
  (household_key, severity, entity, odoo_id, field, md5(value), md5(reason));
CREATE INDEX IF NOT EXISTS issue_status ON migration.issue (status, severity);

-- What a run changed in records that were already in: one row per field updated, record
-- added to a household that was in, record set inactive or made active again
CREATE TABLE IF NOT EXISTS migration.change (
  change_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id         text NOT NULL,
  household_key  text NOT NULL,
  action         text NOT NULL CHECK (action IN ('UPDATED', 'OVERWRITTEN', 'ADDED', 'SET_INACTIVE', 'ACTIVE_AGAIN',
                                               'KEPT')),
  kind           text NOT NULL,
  odoo_id        bigint,
  gen2_id        text NOT NULL,
  field          text NOT NULL DEFAULT '',
  old_value      text,
  new_value      text,
  changed_at     timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS change_run ON migration.change (run_id, action);
CREATE INDEX IF NOT EXISTS change_household ON migration.change (household_key);

-- The statuses, as checks of their own (an earlier version had them inline)
ALTER TABLE migration.run DROP CONSTRAINT IF EXISTS run_status_check;
ALTER TABLE migration.run ADD CONSTRAINT run_status_check CHECK (status IN (
  'RUNNING', 'COMPLETED', 'COMPLETED_WITH_FAILURES', 'COMPLETED_WITH_CONFLICTS', 'STOPPED', 'FAILED', 'INTERRUPTED'));
-- LOADED: in, as farmer profile has it. FAILED: not in. CHANGED: in, but could not be compared
-- (unreadable, or partly in from before these tables). CONFLICT: changed in farmer profile and
-- edited in the registry: not touched. REMOVED: no longer in farmer profile; set inactive.
ALTER TABLE migration.household_progress DROP CONSTRAINT IF EXISTS household_progress_status_check;
ALTER TABLE migration.household_progress ADD CONSTRAINT household_progress_status_check CHECK (status IN (
  'LOADED', 'FAILED', 'CHANGED', 'CONFLICT', 'REMOVED'));

-- Record history (history.py). Farmer profile keeps its history as field changes in an audit
-- database of its own; the registry keeps a full copy of a record for each approved version.

-- Every farmer profile change (the audit database's g2p_change_log), unchanged, with the
-- registry record it is about. status: linked (the record is in the registry), not_migrated
-- (it is not), other_model (a farmer profile model with no register, e.g. g2p.reg.id).
CREATE TABLE IF NOT EXISTS migration.gen1_change_log (
  gen1_log_id      bigint PRIMARY KEY,    -- g2p_change_log.id
  model            text,                  -- Odoo model, e.g. res.partner
  model_name       text,
  res_id           bigint,                -- the Odoo record's id
  name             text,
  method           text,                  -- create, write, unlink
  log_type         text,                  -- full (old and new values) or fast (new values only)
  gen1_user_id     integer,
  user_login       text,                  -- res_users.login in farmer profile
  http_session_id  integer,
  http_request_id  integer,               -- changes made in one request become one version
  changed_at       timestamp,
  kind             text,                  -- migrated_record kind of the record
  gen2_id          text,                  -- internal_record_id in the registry
  status           text NOT NULL CHECK (status IN ('linked', 'not_migrated', 'other_model')),
  run_id           text NOT NULL
);
CREATE INDEX IF NOT EXISTS gen1_change_log_gen2 ON migration.gen1_change_log (gen2_id);
CREATE INDEX IF NOT EXISTS gen1_change_log_record ON migration.gen1_change_log (model, res_id);

-- Every field of every change: its old and new value, as farmer profile stored and showed them.
-- A photo's value is kept once, in gen1_image, and the line holds its sha256; the four smaller
-- copies Odoo makes of each photo are not kept (values_kept says so).
-- used: what the history made of the line: version (in a version in the registry),
-- no_gen2_change (it changes nothing the registry has), no_gen2_field (no registry column),
-- not_in_registry (its record was left out, e.g. a phone that is not a number), before_approval,
-- not_approved (the farmer was never approved), not_a_change (a read), unparsed, old_value_unknown
-- (a fast log with no earlier value).
CREATE TABLE IF NOT EXISTS migration.gen1_change_log_line (
  gen1_line_id      bigint PRIMARY KEY,   -- g2p_change_log_line.id
  gen1_log_id       bigint,               -- migration.gen1_change_log.gen1_log_id
  field_id          integer,
  field_name        text,
  field_description text,
  old_value         text,
  new_value         text,
  old_value_text    text,
  new_value_text    text,
  values_kept       text,                 -- null: as in farmer profile; sha256: in gen1_image; resized: not kept
  changed_at        timestamp,
  used              text,
  run_id            text NOT NULL
);
CREATE INDEX IF NOT EXISTS gen1_change_log_line_log ON migration.gen1_change_log_line (gen1_log_id);

-- Each distinct photo in the change log, once
CREATE TABLE IF NOT EXISTS migration.gen1_image (
  sha256         text PRIMARY KEY,
  value          text NOT NULL,           -- as the change log has it
  first_line_id  bigint NOT NULL
);

-- Every farmer profile update request (res_partner_change_request), with the farmer or household
CREATE TABLE IF NOT EXISTS migration.gen1_change_request (
  gen1_request_id          bigint PRIMARY KEY,
  partner_id               bigint,
  name                     text,
  state                    text,          -- draft, pending, approved, rejected
  request_source           text,          -- odoo, portal, api
  requested_by             text,          -- logins in farmer profile
  validator                text,
  new_values               jsonb,
  update_message           text,
  replace_related_records  boolean,
  validated_on             timestamp,
  requested_at             timestamp,
  kind                     text,
  gen2_id                  text,
  status                   text NOT NULL CHECK (status IN ('linked', 'not_migrated')),
  run_id                   text NOT NULL
);
CREATE INDEX IF NOT EXISTS gen1_change_request_gen2 ON migration.gen1_change_request (gen2_id);

-- Every history row the migration wrote in the registry. Such a row is not an edit made in the
-- registry: the delta and the health check leave it out.
-- version: version1 (a record whose farmer was never approved: the record as migrated),
-- baseline (the record when its farmer was first approved, or when the change log starts),
-- change (after the farmer profile changes in gen1_log_ids).
CREATE TABLE IF NOT EXISTS migration.history_version (
  history_record_id  text PRIMARY KEY,
  register           text NOT NULL,
  internal_record_id text NOT NULL,
  household_key      text NOT NULL,
  version            text NOT NULL CHECK (version IN ('version1', 'baseline', 'change')),
  gen1_log_ids       bigint[],
  approved_by        text,
  approved_at        timestamp,
  run_id             text NOT NULL
);
CREATE INDEX IF NOT EXISTS history_version_record ON migration.history_version (internal_record_id);

-- One row per Gen1 document reference: the old MinIO reference, the new Garage
-- reference and the Gen2 record, so each document can be validated per record.
CREATE TABLE IF NOT EXISTS migration.document_map (
  entity                  text   NOT NULL,   -- land or farmer
  gen1_record_id          bigint NOT NULL,   -- Odoo id of the land or the farmer
  gen1_storage_file_id    bigint NOT NULL,   -- the old MinIO reference: Gen1 storage_file.id
  functional_record_id    text,              -- the farmer's FR- id
  gen2_internal_record_id text,              -- the Gen2 land or farmer
  document_kind           text,              -- land_certificate, land_document, other_document
  label                   text,              -- the slot in Gen2's farmer documents section
  minio_bucket            text,
  minio_key               text,
  file_name               text,
  gen1_checksum           text,              -- SHA-1, as Odoo computed it
  size                    bigint,
  mimetype                text,
  gen2_document_id        text,              -- the new reference: g2p_registry_documents.document_id
  garage_bucket           text,
  garage_key              text,
  status                  text   NOT NULL,
  note                    text,
  run_id                  text,
  updated_at              timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (entity, gen1_record_id, gen1_storage_file_id)
);

-- One row per farmer photo (gen1-photos-to-garage, link): the Gen1 photo, the Gen2 photo
-- in Garage, the original kept in the archive, and the Gen2 farmer it is linked to, so
-- each photo can be checked against its farmer after the migration. A photo is not a
-- storage_file, so it is not in document_map.
CREATE TABLE IF NOT EXISTS migration.photo_map (
  partner_id              bigint PRIMARY KEY, -- Odoo res_partner id of the farmer
  farmer_id               text,              -- the farmer's FR- id in farmer profile
  gen1_attachment_id      bigint,            -- ir_attachment.id of image_1920
  gen2_internal_record_id text,              -- the Gen2 farmer
  functional_record_id    text,              -- the Gen2 farmer's FR- id
  gen2_document_id        text,              -- g2p_registry_documents.document_id = record_image_document_id
  garage_bucket           text,
  garage_key              text,              -- the Gen2 photo (empty when it could not be made)
  size                    bigint,
  md5                     text,
  content_type            text,
  original_key            text,              -- the Gen1 original, byte for byte, in the archive prefix
  original_size           bigint,
  original_md5            text,
  status                  text   NOT NULL,   -- see gen1-photos-to-garage/README.md, "Link"
  note                    text,
  photo_run               text,              -- the photo run folder the row comes from
  run_id                  text,              -- the link run that wrote the row
  updated_at              timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS photo_map_gen2 ON migration.photo_map (gen2_internal_record_id);
