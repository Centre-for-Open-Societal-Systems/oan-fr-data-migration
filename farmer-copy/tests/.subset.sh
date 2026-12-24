#!/usr/bin/env bash
# The tests of export.sql and load.sh, against a small PostgreSQL that this script creates, with
# made-up data, and removes again. Needs initdb, pg_ctl and psql (PGBIN=<their folder>, or on
# PATH) and openssl.
#   bash farmer-copy/tests/test.sh
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tool=$here/../load.sh
export_sql=$here/../export.sql
[[ -n ${PGBIN:-} ]] && PATH=$PGBIN:$PATH
command -v initdb >/dev/null && command -v pg_ctl >/dev/null || { echo "initdb and pg_ctl not found: set PGBIN" >&2; exit 2; }

work=$(mktemp -d)
native() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else printf '%s' "$1"; fi; }
port=${TEST_PORT:-55981}
cleanup() {
    pg_ctl -D "$work/data" -m immediate stop >/dev/null 2>&1
    rm -rf "$work"
}
trap cleanup EXIT

initdb --no-sync -D "$work/data" -U postgres -A trust -E UTF8 --no-locale >"$work/initdb.log" 2>&1 || { cat "$work/initdb.log"; exit 2; }
printf '%s\n' "shared_buffers = 16MB" "work_mem = 2MB" "maintenance_work_mem = 16MB" "max_connections = 20" \
    "listen_addresses = '127.0.0.1'" "unix_socket_directories = ''" "port = $port" "fsync = off" >>"$work/data/postgresql.conf"
pg_ctl -D "$work/data" -l "$work/server.log" -w start >/dev/null </dev/null || { cat "$work/server.log"; exit 2; }

for name in source target idgen mds; do
    printf '%s\n' "[$name]" "host=127.0.0.1" "port=$port" "user=postgres" "dbname=$name" ""
done >"$work/pg_service.conf"
export PGSERVICEFILE; PGSERVICEFILE=$(native "$work/pg_service.conf")
export TARGET_SERVICE=target IDGEN_SERVICE=idgen
SOURCE_SERVICE=source
unset MDS_SERVICE

admin() { psql -X -q -h 127.0.0.1 -p "$port" -U postgres -v ON_ERROR_STOP=1 "$@"; }
q() { admin -A -t -d "$1" -c "$2" | tr -d '\r'; }                       # <database> <sql>
run_sql() { admin -d "$1" -c "$2" >/dev/null || { echo "setup failed in $1"; exit 2; }; }
load() { local db=$1; shift; admin -d "$db" "$@" >/dev/null || { echo "setup failed in $db"; exit 2; }; }

# Templates, so that every case starts from the same databases.
for name in source_t target_t idgen_t mds_t; do run_sql postgres "CREATE DATABASE $name"; done
load source_t -f "$(native "$here/registry.sql")"
load source_t -v first=1 -v count=20 -f "$(native "$here/rows.sql")"
run_sql source_t "CREATE SCHEMA migration; CREATE TABLE migration.migrated_record (kind text, odoo_id bigint, gen2_id text, removed_run_id text);
  INSERT INTO migration.migrated_record (gen2_id) SELECT internal_record_id FROM (
    SELECT internal_record_id FROM g2p_register_households UNION ALL SELECT internal_record_id FROM g2p_register_farmers
    UNION ALL SELECT internal_record_id FROM g2p_register_household_members UNION ALL SELECT internal_record_id FROM g2p_register_farmer_phones
    UNION ALL SELECT internal_record_id FROM g2p_register_lands UNION ALL SELECT internal_record_id FROM g2p_register_crops
    UNION ALL SELECT internal_record_id FROM g2p_register_livestocks UNION ALL SELECT internal_record_id FROM g2p_register_farm_inputs
    UNION ALL SELECT internal_record_id FROM g2p_register_membership_details) r;
  -- a draft: in the migration's list and in no register table
  INSERT INTO migration.migrated_record (gen2_id) VALUES ('draft-only');"
load target_t -f "$(native "$here/registry.sql")"
load target_t -v first=901 -v count=3 -f "$(native "$here/rows.sql")"
run_sql idgen_t "CREATE TABLE id_pool_farmer (id_value varchar(32) PRIMARY KEY, status varchar(16) NOT NULL DEFAULT 'AVAILABLE', created_at timestamptz NOT NULL DEFAULT now(), issued_at timestamptz);
  CREATE TABLE id_pool_household (LIKE id_pool_farmer INCLUDING ALL);
  INSERT INTO id_pool_farmer (id_value) VALUES ('2000000001'), ('5555555555');"
run_sql mds_t "CREATE TABLE g2p_geo_level_values (level_value_id text PRIMARY KEY);
  CREATE TABLE g2p_attribute_values (value_id text, attribute_id text, value_code text);
  INSERT INTO g2p_geo_level_values VALUES ('region-1'), ('kebele-1');
  INSERT INTO g2p_attribute_values VALUES ('1', 'GENDER', 'male'), ('2', 'LAND_SIZE_UNIT', 'HECTARE');"

fresh() { # one psql for all: starting one is slow on some machines
    local steps=()
    for name in source target idgen mds; do
        steps+=(-c "DROP DATABASE IF EXISTS $name WITH (FORCE)")
        steps+=(-c "CREATE DATABASE $name TEMPLATE ${name}_t")
    done
    admin -d postgres "${steps[@]}" >/dev/null 2>&1 || { echo "setup failed"; exit 2; }
}
# Every row of every table of a database, as one hash.
state() {
    q "$1" "SELECT md5(coalesce(string_agg(x.h, '' ORDER BY x.t), '')) FROM (
        SELECT table_schema || '.' || table_name AS t,
               md5(query_to_xml(format('SELECT * FROM %I.%I ORDER BY 1', table_schema, table_name), true, false, '')::text) AS h
          FROM information_schema.tables WHERE table_type = 'BASE TABLE' AND table_schema NOT IN ('pg_catalog', 'information_schema')
           AND table_name NOT IN ('g2p_register_section_documents', 'g2p_intake_form_farmers', 'outgoing_raw_data')) x"
}

passed=0 failures=0 case_name=
begin() { case_name=$1; printf '... %s (%ss)\n' "$1" "$SECONDS"; fresh; }
ok() { # <what> <command...>
    local what=$1; shift
    if "$@" >/dev/null 2>&1; then passed=$((passed + 1)); else
        failures=$((failures + 1)); printf 'FAIL %s: %s\n' "$case_name" "$what"
        printf '%s\n' "${output:-}" | sed 's/^/    | /'
    fi
}
has() { [[ $output == *"$1"* ]]; }
lacks() { [[ $output != *"$1"* ]]; }
eq() { [[ $1 == "$2" ]]; }
export_stream() { PGSERVICE=$SOURCE_SERVICE psql -X -q -A -t <"$export_sql"; }
# Output goes through a file: on Git Bash a new session stalls while the caller waits in a read on
# a pipe, as $( ) does.
captured() { "$@" >"$work/out" 2>&1; status=$?; output=$(tr -d '\r' <"$work/out"); }
through() { export_stream | bash "$tool" "$@"; }
copy() { captured through "$@"; }
# the load alone, given a stream held in a variable
load_stream() { local stream=$1; shift; printf '%s' "$stream" >"$work/given"; captured bash "$tool" "$@" <"$work/given"; }
stops_with() { # <text> [load.sh arguments]: the run stops, saves nothing and shows no row value
    local text=$1; shift
    local before after
    before=$(state target)$(state idgen)
    copy --apply "$@"
    after=$(state target)$(state idgen)
    ok "exit status of a stop" eq "$status" 2
    ok "says: $text" has "$text"
    ok "nothing saved" has "Result: nothing was saved"
    ok "databases unchanged" eq "$before" "$after"
    ok "no row value shown" lacks "Secretname"
}
farmers="SELECT count(*) FROM g2p_register_farmers"

begin "real run"
older=$(q target "SELECT md5(string_agg(f::text, '' ORDER BY internal_record_id)) FROM g2p_register_farmers f")
source_before=$(state source)
copy --apply
ok "exit status" eq "$status" 0
ok "saved" has "Result: saved"
ok "farmers" eq "$(q target "$farmers")" 23
ok "history" eq "$(q target "SELECT count(*) FROM g2p_register_history_farmers WHERE change_request_id IS NULL")" 43
ok "text arrives as it left" eq "$(q source "SELECT md5(string_agg(first_name, '' ORDER BY internal_record_id)) FROM g2p_register_farmers")" \
    "$(q target "SELECT md5(string_agg(first_name, '' ORDER BY internal_record_id)) FROM g2p_register_farmers WHERE functional_record_id < 'FR-2000000900'")"
ok "land words kept" eq "$(q target "SELECT DISTINCT current_land_use || '/' || soil_fertility || '/' || means_of_acquisition FROM g2p_register_lands")" "Agricultural/Medium/Inheritance"
ok "file references empty" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE record_image_document_id IS NOT NULL AND functional_record_id < 'FR-2000000900'")" 0
ok "certificate not claimed" eq "$(q target "SELECT count(*) FROM g2p_register_lands WHERE certificate_provided AND certificate_storage_id IS NULL")" 0
ok "older farmers unchanged" eq "$older" "$(q target "SELECT md5(string_agg(f::text, '' ORDER BY internal_record_id)) FROM g2p_register_farmers f WHERE functional_record_id >= 'FR-2000000900'")"
ok "pool" eq "$(q idgen "SELECT count(*) FROM id_pool_farmer WHERE status = 'TAKEN'")" 20
ok "pool household" eq "$(q idgen "SELECT count(*) FROM id_pool_household WHERE status = 'TAKEN'")" 20
ok "other number free" eq "$(q idgen "SELECT status FROM id_pool_farmer WHERE id_value = '5555555555'")" AVAILABLE
ok "score queue" eq "$(q target "SELECT count(*) FROM g2p_completion_score_computation_queue WHERE compute_status = 'PENDING'")" 40
ok "source untouched" eq "$source_before" "$(state source)"
ok "emptied counted" has "certificate_storage_id: 20"
ok "hidden versions" has "will not show on the history page: 20"
ok "left out counted" has "g2p_register_section_documents: 20"
ok "draft counted" has "intake drafts and the like): 1"

# (the same databases)
# --- the ID generator ------------------------------------------------------------------------
begin "number already TAKEN"
run_sql idgen "UPDATE id_pool_farmer SET status = 'TAKEN' WHERE id_value = '2000000001'"
stops_with "numbers already TAKEN in the ID generator with no record on the target: 1"
copy --apply --accept-reserved
ok "accepted" has "Result: saved"

begin "the target's commit fails"
run_sql target "CREATE TABLE allowed (name varchar PRIMARY KEY);
  ALTER TABLE g2p_register_farmers ADD FOREIGN KEY (last_approved_by) REFERENCES allowed (name) DEFERRABLE INITIALLY DEFERRED NOT VALID"
target_before=$(state target)
copy --apply
ok "exit status" eq "$status" 1
ok "not confirmed" has "NOT CONFIRMED on the target"
ok "SQLSTATE only" has "target: database error, SQLSTATE 23503"
ok "no value" lacks "checker"
ok "target unchanged" eq "$target_before" "$(state target)"
ok "numbers stay" eq "$(q idgen "SELECT count(*) FROM id_pool_farmer WHERE status = 'TAKEN'")" 20
run_sql target "DROP TABLE allowed CASCADE"
stops_with "numbers already TAKEN in the ID generator with no record on the target: 40"
copy --apply --accept-reserved
ok "second run saves" has "Result: saved"

# --- what stops the copy -----------------------------------------------------------------
printf '%s checks passed, %s failed\n' "$passed" "$failures"
((failures == 0))
