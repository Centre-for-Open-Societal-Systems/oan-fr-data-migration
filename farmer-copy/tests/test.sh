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
# the list of old and new Farmer IDs: a folder of its own, outside the tool's
export ID_LIST=$work/lists/ids
SOURCE_SERVICE=source
unset MDS_SERVICE

admin() { psql -X -q -h 127.0.0.1 -p "$port" -U postgres -v ON_ERROR_STOP=1 "$@"; }
q() { admin -A -t -d "$1" -c "$2" | tr -d '\r'; }                       # <database> <sql>
run_sql() { admin -d "$1" -c "$2" >/dev/null || { echo "setup failed in $1"; exit 2; }; }
load() { local db=$1; shift; admin -d "$db" "$@" >/dev/null || { echo "setup failed in $db"; exit 2; }; }

# Templates, so that every case starts from the same databases.
for name in source_t target_t idgen_t mds_t; do run_sql postgres "CREATE DATABASE $name"; done
load source_t -f "$(native "$here/registry.sql")"
load source_t -v first=1 -v count=20 -v base=200000000000 -v legacy=1 -f "$(native "$here/rows.sql")"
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
load target_t -v first=901 -v count=3 -v base=2000000000 -v legacy=0 -f "$(native "$here/rows.sql")"
run_sql idgen_t "CREATE TABLE id_pool_farmer (id_value varchar(32) PRIMARY KEY, status varchar(16) NOT NULL DEFAULT 'AVAILABLE', created_at timestamptz NOT NULL DEFAULT now(), issued_at timestamptz);
  CREATE TABLE id_pool_household (LIKE id_pool_farmer INCLUDING ALL);
  INSERT INTO id_pool_farmer (id_value) SELECT (7000000000 + i)::text FROM generate_series(1, 60) i;"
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
    rm -rf "$work/lists" && mkdir "$work/lists"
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
older_ids="md5('farmer901'), md5('farmer902'), md5('farmer903')"
pool_taken="SELECT count(*) FROM id_pool_farmer WHERE status = 'TAKEN'"
# rows of the target that hold one of the source's 12-digit numbers, in any column
old_left() {
    q target "SELECT count(*) FROM (SELECT to_jsonb(t)::text AS x FROM g2p_register_farmers t
        UNION ALL SELECT to_jsonb(t)::text FROM g2p_register_history_farmers t
        UNION ALL SELECT to_jsonb(t)::text FROM g2p_register_lands t) a WHERE x ~ '2000000000[0-9][0-9]'"
}
# legacy_farmer_id by record, as one text
legacy() {
    q "$1" "SELECT md5(string_agg(internal_record_id || coalesce(legacy_farmer_id, '-'), ',' ORDER BY internal_record_id))
              FROM g2p_register_farmers WHERE internal_record_id NOT IN ($older_ids)"
}
saved_list() { [[ $(tail -n 1 "$1" | tr -d '\r') == "# SAVED" ]]; }
pairs() { grep -c $'^FR-[0-9]\{12\}\tFR-7[0-9]\{9\}\r\{0,1\}$' "$1"; }

# TEST_PART=1 to 6 runs one part, so that the parts can run side by side (give each its own
# TEST_PORT); without it the whole script runs.
part() { [[ -z ${TEST_PART:-} || $TEST_PART == "$1" ]]; }

if part 1; then
# --- the ordinary run -------------------------------------------------------------------
begin "trial run"
before=$(state source)$(state target)$(state idgen)
copy
ok "exit status" eq "$status" 0
ok "the mode is said at the start and the end" eq "$(grep -c "Farmer copy, mode: trial run" <<<"$output")" 2
ok "counts" has "g2p_register_farmers: 20 / 20 / 0 / 0"
ok "nothing saved" has "Result: nothing was saved (trial run)"
ok "Master Data" has "Master Data ids: not checked"
ok "scores queued" has "Completion score requests queued: 40"
ok "numbers" has "marked TAKEN in the ID generator: 40"
ok "new IDs" has "New Farmer IDs taken from the ID generator: 20"
ok "a trial writes no list" test ! -e "$ID_LIST"
ok "nothing changed anywhere" eq "$before" "$(state source)$(state target)$(state idgen)"
ok "no row value shown" lacks "Secretname"
ok "no phone shown" lacks "0900000001"

begin "real run"
older=$(q target "SELECT md5(string_agg(f::text, '' ORDER BY internal_record_id)) FROM g2p_register_farmers f")
source_legacy=$(legacy source)
source_before=$(state source)
copy --apply
ok "exit status" eq "$status" 0
ok "saved" has "Result: saved"
ok "farmers" eq "$(q target "$farmers")" 23
ok "history" eq "$(q target "SELECT count(*) FROM g2p_register_history_farmers WHERE change_request_id IS NULL")" 43
ok "text arrives as it left" eq "$(q source "SELECT md5(string_agg(first_name, '' ORDER BY internal_record_id)) FROM g2p_register_farmers")" \
    "$(q target "SELECT md5(string_agg(first_name, '' ORDER BY internal_record_id)) FROM g2p_register_farmers WHERE internal_record_id NOT IN ($older_ids)")"
ok "land words kept" eq "$(q target "SELECT DISTINCT current_land_use || '/' || soil_fertility || '/' || means_of_acquisition FROM g2p_register_lands")" "Agricultural/Medium/Inheritance"
ok "file references empty" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE record_image_document_id IS NOT NULL AND internal_record_id NOT IN ($older_ids)")" 0
ok "certificate not claimed" eq "$(q target "SELECT count(*) FROM g2p_register_lands WHERE certificate_provided AND certificate_storage_id IS NULL")" 0
ok "older farmers unchanged" eq "$older" "$(q target "SELECT md5(string_agg(f::text, '' ORDER BY internal_record_id)) FROM g2p_register_farmers f WHERE internal_record_id IN ($older_ids)")"
ok "pool" eq "$(q idgen "SELECT count(*) FROM id_pool_farmer WHERE status = 'TAKEN'")" 20
ok "pool household" eq "$(q idgen "SELECT count(*) FROM id_pool_household WHERE status = 'TAKEN'")" 20
ok "taken as the generator takes one, with issued_at" eq "$(q idgen "$pool_taken AND issued_at IS NOT NULL")" 20
households="SELECT md5(string_agg(internal_record_id || functional_record_id, ',' ORDER BY internal_record_id)) FROM g2p_register_households"
ok "household IDs stay" eq "$(q source "$households")" "$(q target "$households WHERE functional_record_id <> ALL (ARRAY['HH-3000000901', 'HH-3000000902', 'HH-3000000903'])")"
ok "other numbers free" eq "$(q idgen "SELECT count(*) FROM id_pool_farmer WHERE status = 'AVAILABLE'")" 40
ok "every farmer has a new ID from the generator" eq "$(q target "SELECT count(DISTINCT functional_record_id) FROM g2p_register_farmers
    WHERE internal_record_id NOT IN ($older_ids) AND functional_record_id ~ '^FR-70000000[0-9]{2}$'")" 20
ok "no old ID is left" eq "$(old_left)" 0
ok "search text holds the new ID" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE search_text LIKE functional_record_id || ' Secretname %'")" 23
ok "history holds the new ID" eq "$(q target "SELECT count(*) FROM g2p_register_history_farmers h JOIN g2p_register_farmers f USING (internal_record_id)
    WHERE h.functional_record_id = f.functional_record_id AND h.legacy_farmer_id IS NOT DISTINCT FROM f.legacy_farmer_id")" 46
ok "the name of a farmer without names follows" eq "$(q target "SELECT record_name = 'Farmer ' || left(functional_record_id, 8) FROM g2p_register_farmers WHERE internal_record_id = md5('farmer3')")" t
ok "legacy_farmer_id as on the source" eq "$(legacy target)" "$source_legacy"
ok "empty ones stay empty" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE internal_record_id NOT IN ($older_ids) AND legacy_farmer_id IS NULL")" 2
ok "the list has a pair per farmer" eq "$(pairs "$ID_LIST")" 20
ok "the list is marked saved" saved_list "$ID_LIST"
ok "the pairs are the target's" eq "$(grep '^FR-' "$ID_LIST" | tr -d '\r' | cut -f2 | sort | tr '\n' ' ')" \
    "$(q target "SELECT functional_record_id FROM g2p_register_farmers WHERE internal_record_id NOT IN ($older_ids) ORDER BY 1" | tr '\n' ' ')"
ok "no ID is printed" lacks "FR-"
if ! command -v cygpath >/dev/null; then ok "the list is its owner's only" eq "$(stat -c %a "$ID_LIST")" 600; fi
ok "score queue" eq "$(q target "SELECT count(*) FROM g2p_completion_score_computation_queue WHERE compute_status = 'PENDING'")" 40
ok "source untouched" eq "$source_before" "$(state source)"
ok "emptied counted" has "certificate_storage_id: 20"
ok "hidden versions" has "will not show on the history page: 20"
ok "left out counted" has "g2p_register_section_documents: 20"
ok "draft counted" has "intake drafts and the like): 1"

# (the same databases)
after_first=$(state target)$(state idgen)
copy --apply
ok "rerun exit status" eq "$status" 0
ok "rerun adds nothing" has "g2p_register_farmers: 20 / 0 / 20 / 0"
ok "nor history" has "g2p_register_history_farmers: 40 / 0 / 40 / 0"
ok "no clash from the new IDs" lacks "already used"
ok "rerun queues nothing" has "Completion score requests queued: 0"
ok "rerun takes no new ID" has "New Farmer IDs taken from the ID generator: 0"
ok "rerun changes nothing" eq "$after_first" "$(state target)$(state idgen)"

run_sql target "UPDATE g2p_register_farmers SET first_name = 'Secretname changed', record_image_document_id = 'added-later' WHERE internal_record_id = md5('farmer2');
  UPDATE g2p_register_lands SET certificate_storage_id = 'added-later' WHERE link_internal_record_id = md5('farmer3')"
changed=$(state target)
copy --apply
ok "changed is reported" has "g2p_register_farmers: 20 / 0 / 19 / 1"
ok "a file added later is not a change" has "g2p_register_lands: 20 / 0 / 20 / 0"
ok "changed is not overwritten" eq "$changed" "$(state target)"

begin "no scores"
copy --apply --no-scores
ok "none queued" eq "$(q target "SELECT count(*) FROM g2p_completion_score_computation_queue")" 0

fi

if part 2; then
# --- clashes ------------------------------------------------------------------------------
begin "numbers the target holds are not given"
run_sql target "UPDATE g2p_register_farmers SET functional_record_id = 'FR-7000000001' WHERE internal_record_id = md5('farmer901');
  INSERT INTO g2p_functional_id_generation_queue VALUES ('q', 'reg-farmer', 'someone', '7000000002', 'FR-')"
run_sql source "UPDATE g2p_register_farmers SET legacy_farmer_id = 'FR-7000000003' WHERE internal_record_id = md5('farmer1')"
copy --apply
ok "saved" has "Result: saved"
ok "none of them was given" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE internal_record_id NOT IN ($older_ids) AND functional_record_id IN ('FR-7000000001', 'FR-7000000002', 'FR-7000000003')")" 0
begin "household ID taken"
run_sql target "UPDATE g2p_register_households SET functional_record_id = 'HH-3000000001' WHERE functional_record_id = 'HH-3000000901'"
stops_with "household ID already used by another record on the target: 1"
begin "internal ID taken"
run_sql target "UPDATE g2p_register_farmers SET internal_record_id = md5('farmer1') WHERE functional_record_id = 'FR-2000000901'"
stops_with "internal ID already used by another record on the target: 1"
begin "internal ID in a draft"
run_sql target "INSERT INTO g2p_intake_form_farmers (internal_record_id) VALUES (md5('farmer1'))"
stops_with "internal ID already used by another record on the target: 1"
begin "Fayda number taken"
run_sql target "UPDATE g2p_register_farmers SET foundational_id = '1000 0000 000 00001' WHERE functional_record_id = 'FR-2000000901'"
stops_with "Fayda number already used by another record on the target: 1"
begin "Fayda number in a pending intake"
run_sql target "INSERT INTO g2p_intake_form_submissions VALUES ('00000000-0000-0000-0000-000000000001', 'PENDING');
  INSERT INTO g2p_intake_form_farmers (submission_id, internal_record_id, foundational_id) VALUES ('00000000-0000-0000-0000-000000000001', 'x', '1000000000000001')"
stops_with "Fayda number already used by another record on the target: 1"
begin "phone taken"
run_sql target "UPDATE g2p_register_farmer_phones SET phone_e164 = '+251900000001' WHERE internal_record_id = md5('phone901')"
stops_with "phone number already used by another record on the target: 1"
copy --allow-shared-phone --apply
ok "allowed shared phone" has "Result: saved"

# --- the ID generator ------------------------------------------------------------------------
begin "number already TAKEN"
run_sql idgen "INSERT INTO id_pool_household (id_value, status) VALUES ('3000000001', 'TAKEN')"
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
ok "numbers stay" eq "$(q idgen "$pool_taken")" 20
ok "the list is there and not marked saved" eq "$(pairs "$ID_LIST")" 20
ok "so it is known as not valid" eq "$(grep -c "^# SAVED" "$ID_LIST")" 0
first_list=$ID_LIST ID_LIST=$work/lists/second
run_sql target "DROP TABLE allowed CASCADE"
stops_with "numbers already TAKEN in the ID generator with no record on the target: 20"
ok "the unused Farmer numbers are counted" has "that no record of the target holds: 20"
copy --apply --accept-reserved
ok "second run saves" has "Result: saved"
ok "with new numbers" eq "$(q idgen "$pool_taken")" 40
ok "and its own list" saved_list "$ID_LIST"
ID_LIST=$first_list

fi

if part 3; then
# --- the new Farmer IDs ------------------------------------------------------------------------
begin "a real run without a place for the list"
before=$(state target)$(state idgen)
ID_LIST= copy --apply
ok "exit status" eq "$status" 2
ok "says why" has "a real run needs ID_LIST"
ok "stops before it starts" lacks "Export stream"
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
ID_LIST= copy
ok "a trial needs none" eq "$status" 0

begin "a list that is there already"
printf 'kept\n' >"$ID_LIST"
stops_with "the file named by ID_LIST exists already"
ok "not written over" eq "$(cat "$ID_LIST")" kept

begin "a list in the folder of the tool"
inside=$here/../never-a-list
ID_LIST=$inside stops_with "inside the folder of the tool"
ok "not created" test ! -e "$inside"
ID_LIST=$here/never-a-list stops_with "inside the folder of the tool"
# an exported CDPATH must not make the check look at another folder of the same name
mkdir -p "$work/other/tests"
cd "$here/.." || exit 2
CDPATH=$work/other ID_LIST=tests/never-a-list stops_with "inside the folder of the tool"
ok "not created through CDPATH" test ! -e "$here/never-a-list"
cd "$work" || exit 2

begin "a list in a folder that is not there"
ID_LIST=$work/nowhere/ids stops_with "the folder of ID_LIST is not there"

begin "too few free numbers"
run_sql idgen "DELETE FROM id_pool_farmer WHERE id_value > '7000000005'"
stops_with "too few free Farmer numbers: needed 20, free 5"
ok "no list" test ! -e "$ID_LIST"

begin "a number another session holds is passed over"
( admin -d idgen -c "BEGIN; SELECT 1 FROM id_pool_farmer WHERE id_value <= '7000000010' FOR UPDATE; SELECT pg_sleep(45)" >/dev/null 2>&1 ) &
for _ in $(seq 1 50); do
    [[ $(q idgen "SELECT count(*) FROM pg_stat_activity WHERE wait_event = 'PgSleep' AND datname = 'idgen'") == 1 ]] && break
    sleep 0.2
done
copy --apply
ok "saved" has "Result: saved"
ok "none of the held numbers was given" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE functional_record_id BETWEEN 'FR-7000000001' AND 'FR-7000000010'")" 0
ok "every farmer got another one" eq "$(q target "SELECT count(*) FROM g2p_register_farmers WHERE functional_record_id ~ '^FR-70000000[0-9]{2}$'")" 20
q idgen "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE '%pg_sleep(45)%' AND pid <> pg_backend_pid()" >/dev/null
wait

# The proofs before the end: a rule on the test target changes what was just written.
spoil() { run_sql target "CREATE RULE spoil AS ON INSERT TO g2p_register_farmers DO ALSO UPDATE g2p_register_farmers SET $1 WHERE internal_record_id = NEW.internal_record_id"; }
begin "a written farmer without a 10-digit ID"
spoil "functional_record_id = 'X-' || internal_record_id"
stops_with "check failed, farmers without a Farmer ID of FR- and 10 digits: 20"
ok "no list" test ! -e "$ID_LIST"
begin "an old Farmer ID left after writing"
spoil "first_name = 'Secretname 200000000001'"
stops_with "check failed, an old Farmer ID is left in g2p_register_farmers: 20"
begin "legacy_farmer_id not as on the source"
spoil "legacy_farmer_id = 'other'"
stops_with "check failed, legacy_farmer_id differs from the source in g2p_register_farmers: 20"

begin "a later run with one more farmer"
copy --apply
ok "first run" has "Result: saved"
ids=$(q target "SELECT string_agg(internal_record_id || functional_record_id, ',' ORDER BY internal_record_id) FROM g2p_register_farmers")
copy --apply
ok "nothing new needs no new list" has "Result: saved"
ID_LIST=$work/lists/none copy --apply
ok "and writes none" test ! -e "$work/lists/none"
load source -v first=21 -v count=1 -v base=200000000000 -v legacy=1 -f "$(native "$here/rows.sql")"
run_sql source "INSERT INTO migration.migrated_record (gen2_id) SELECT md5(k || '21') FROM unnest(ARRAY['farmer', 'household', 'member', 'phone', 'land', 'crop', 'livestock', 'inputs', 'membership']) k"
stops_with "the file named by ID_LIST exists already"
ID_LIST=$work/lists/second copy --apply
ok "saved" has "Result: saved"
ok "one new ID" has "New Farmer IDs taken from the ID generator: 1"
ok "the list holds that one" eq "$(pairs "$work/lists/second")" 1
ok "the others keep theirs" eq "$ids" "$(q target "SELECT string_agg(internal_record_id || functional_record_id, ',' ORDER BY internal_record_id) FROM g2p_register_farmers WHERE internal_record_id <> md5('farmer21')")"

begin "an old Farmer ID in another column"
run_sql source "UPDATE g2p_register_farmers SET first_name = 'Secretname 200000000001' WHERE internal_record_id = md5('farmer1')"
stops_with "an old Farmer ID is also in g2p_register_farmers.first_name: 1"
begin "an old Farmer ID in json"
run_sql source "UPDATE g2p_register_farmers SET phone_numbers = '[\"FR-200000000002\"]' WHERE internal_record_id = md5('farmer1')"
stops_with "an old Farmer ID is also in g2p_register_farmers.phone_numbers: 1"

one_version() { # <value of functional_record_id in one history version of a farmer>
    run_sql source "UPDATE g2p_register_history_farmers SET functional_record_id = $1 WHERE history_record_id = md5('h11')"
}
for value in FR-200000009999 FR-5000000001; do
    begin "a history version with another Farmer ID, $value"
    one_version "'$value'"
    stops_with "a Farmer ID that is not the new one would be copied in g2p_register_history_farmers: 1"
done
begin "history versions without a Farmer ID"
one_version "'TEMP-1'"
run_sql source "UPDATE g2p_register_history_farmers SET functional_record_id = NULL WHERE history_record_id = md5('h21')"
copy --apply
ok "goes through" has "Result: saved"
ok "counted" has "no Farmer ID of FR- (empty or temporary), copied as they are: 2"
ok "copied as it is" eq "$(q target "SELECT functional_record_id FROM g2p_register_history_farmers WHERE history_record_id = md5('h11')")" TEMP-1

begin "results of duplicate checks"
run_sql source "CREATE TABLE deduplication_register_results (dedup_result_id varchar PRIMARY KEY, change_request_id varchar, internal_record_id varchar, field_matches jsonb);
  INSERT INTO deduplication_register_results SELECT i::text, 'cr', md5('farmer1'), '{\"first_name\": \"matchedname\"}' FROM generate_series(1, 2) i"
copy --apply
ok "goes through" has "Result: saved"
ok "counted" has "deduplication_register_results: 2"
ok "nothing of them is in the stream" eq "$(export_stream | grep -c matchedname)" 0
ok "nor in the output" lacks "matchedname"

fi

if part 4; then
# --- what stops the copy -----------------------------------------------------------------
begin "a table the copy does not know"
run_sql source "CREATE TABLE g2p_register_new_thing (internal_record_id varchar); INSERT INTO g2p_register_new_thing VALUES (md5('farmer1'))"
stops_with "rows in g2p_register_new_thing, a table the copy does not know: 1"
begin "a column only the source has"
run_sql source "ALTER TABLE g2p_register_farmers ADD nickname varchar; UPDATE g2p_register_farmers SET nickname = 'Secretname'"
stops_with "the target has no column g2p_register_farmers.nickname"
begin "an empty column only the source has"
run_sql source "ALTER TABLE g2p_register_farmers ADD nickname varchar"
copy --apply
ok "goes through" has "Result: saved"
begin "a type that differs"
run_sql target "ALTER TABLE g2p_register_farmers ALTER latitude TYPE numeric"
stops_with "column type differs: g2p_register_farmers.latitude"
begin "a new required column on the target"
run_sql target "ALTER TABLE g2p_register_crops ADD must varchar NOT NULL DEFAULT 'x'; ALTER TABLE g2p_register_crops ALTER must DROP DEFAULT"
stops_with "the target requires g2p_register_crops.must, which the source does not have"
begin "an insert trigger"
run_sql target "CREATE FUNCTION tell() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END';
  CREATE TRIGGER tell AFTER INSERT ON g2p_register_farmers FOR EACH ROW EXECUTE FUNCTION tell()"
stops_with "the target has an insert trigger tell on g2p_register_farmers"
begin "a section the target does not have"
run_sql target "DELETE FROM g2p_register_sections WHERE section_id = 'sec-identity'"
stops_with "section_id ids in g2p_register_history_farmers that the target does not have: 1"
begin "a parent that is not selected"
run_sql source "DELETE FROM migration.migrated_record WHERE gen2_id = md5('farmer1')"
stops_with "records linked to a record that is not selected, in g2p_register_lands: 1"
begin "a child that is not selected"
run_sql source "DELETE FROM migration.migrated_record WHERE gen2_id = md5('land1')"
stops_with "records of a selected record that are not selected themselves, in g2p_register_lands: 1"
begin "a removed record is left out"
run_sql source "UPDATE migration.migrated_record SET removed_run_id = 'r' WHERE gen2_id = md5('land1')"
copy --apply
ok "goes through" has "g2p_register_lands: 19 / 19 / 0 / 0"
begin "a farmer not numbered yet"
run_sql source "UPDATE g2p_register_farmers SET functional_record_id = 'TEMP-1' WHERE internal_record_id = md5('farmer1')"
stops_with "source farmers without a Farmer ID of FR- and at least 10 digits (not numbered yet): 1"
begin "a Fayda check waiting"
run_sql source "UPDATE g2p_register_farmers SET fayda_response = 'ID_CHANGED' WHERE internal_record_id = md5('farmer1')"
stops_with "source farmers waiting for a new Fayda check"

# --- Master Data -------------------------------------------------------------------------------
begin "Master Data complete"
MDS_SERVICE=mds copy
ok "checked" has "Master Data ids: checked, none missing"
export MDS_SERVICE=mds
begin "Master Data lacks a location"
run_sql mds "DELETE FROM g2p_geo_level_values WHERE level_value_id = 'region-1'"
stops_with "ids missing in the target's Master Data, location: 1"
begin "Master Data lacks a code"
run_sql mds "DELETE FROM g2p_attribute_values WHERE value_code = 'male'"
stops_with "ids missing in the target's Master Data, g2p_register_farmers.gender: 1"
unset MDS_SERVICE

fi

if part 5; then
# --- errors, locks, files ------------------------------------------------------------------
begin "a database error quotes no value"
run_sql target "ALTER TABLE g2p_register_farmers ADD CONSTRAINT short CHECK (length(first_name) < 5) NOT VALID"
before=$(state target)$(state idgen)
copy --apply
ok "exit status" eq "$status" 1
ok "SQLSTATE only" has "target: database error, SQLSTATE 23514"
ok "no value" lacks "Secretname"
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"

begin "gives up on a lock"
( admin -d target -c "BEGIN; LOCK TABLE g2p_register_farmers IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep(20)" >/dev/null 2>&1 ) &
for _ in $(seq 1 50); do
    [[ $(q target "SELECT count(*) FROM pg_locks WHERE mode = 'AccessExclusiveLock' AND granted AND relation = 'g2p_register_farmers'::regclass") == 1 ]] && break
    sleep 0.2
done
LOCK_TIMEOUT=1s copy --apply
ok "exit status" eq "$status" 1
ok "lock timeout" has "SQLSTATE 55P03"
ok "nothing saved" has "nothing was saved"
q target "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE '%pg_sleep(20)%' AND pid <> pg_backend_pid()" >/dev/null
wait

begin "a server that is not there"
SOURCE_SERVICE=nowhere copy
ok "exit status" eq "$status" 2
ok "refused" has "the export stream is empty"
TARGET_SERVICE=nowhere copy
ok "exit status without a target" eq "$status" 1
ok "no connection detail" lacks "port $port"

# --- nothing in the stream or in an answer may run -----------------------------------------------
# A harmless marker: a file in the test's own folder, or a table on the test target.
marker=$work/ran
marker_native=$(if command -v cygpath >/dev/null; then cygpath -w "$marker"; else printf '%s' "$marker"; fi)
forge() { # <stream> <lines to add>: with a new end mark that matches
    local body="${1%$'\n'*}"$'\n'"$2"
    printf '%s\n@end\t2\t20\t%s\t%s' "$body" "$(printf '%s\n' "$body" | wc -l)" "$(printf '%s\n' "$body" | sha256sum | cut -d' ' -f1)"
}
nothing_ran() {
    ok "no command ran" test ! -e "$marker"
    ok "no table was created" eq "$(q target "SELECT to_regclass('public.fc_marker') IS NULL")" t
    ok "exit status 1 or 2" test "$status" -eq 1 -o "$status" -eq 2
}
fresh_stream() { rm -f "$marker"; stream=$(export_stream | tr -d '\r'); }

for how in "" --apply; do
    begin "a line psql would read as a command ${how:-in a trial run}"
    fresh_stream
    load_stream "$(forge "$stream" $'\\.\nCREATE TABLE fc_marker (x int);\nCOMMIT;\n\\! echo ran> "'"$marker_native"'"')" $how
    nothing_ran
    ok "says why" has "a line starts with a backslash"

    begin "a command in the line count of the end mark ${how:-in a trial run}"
    fresh_stream
    load_stream "${stream%$'\n'*}"$'\n@end\t2\t20\tapply[$(touch '"$marker"$')]\t0' $how
    nothing_ran
    ok "says why" has "not numbers"

    begin "a line break in a stored code ${how:-in a trial run}"
    rm -f "$marker"
    run_sql source "UPDATE g2p_register_farmers SET gender = 'male' || chr(10) || \$x\$@md|\\.\$x\$ || chr(10) || \$x\$@md|\\! echo ran> \"$marker_native\"\$x\$ WHERE internal_record_id = md5('farmer1')"
    before=$(state target)$(state idgen)
    MDS_SERVICE=mds copy $how
    nothing_ran
    ok "says why" has "control character"
    ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
done

begin "a line break in a text of the stream"
fresh_stream
load_stream "$(forge "$stream" $'@left\t{"what": "a\\\\nb", "n": 1}')" --apply
ok "stopped" eq "$status" 2
ok "says why" has "control character"

# A psql that changes one session's answers, to stand for a database that answers something else.
mkdir -p "$work/shim"
cat_shim() {
    printf '%s\n' '#!/usr/bin/env bash' \
        '[[ ${PGSERVICE:-} == "${SHIM_SERVICE:-}" ]] || exec "$REAL_PSQL" "$@"' \
        '"$REAL_PSQL" "$@" | {' \
        '    ready=0' \
        '    while IFS= read -t 90 -r line; do' \
        '        line=${line%$'"'"'\r'"'"'}' \
        '        [[ $line == @@ready ]] && ready=$((ready + 1))' \
        '        [[ $line == @@ready && $ready == "${SHIM_LOSE_READY:-}" ]] && continue' \
        '        [[ $line == @@ready && $ready == "${SHIM_SLOW_READY:-}" ]] && sleep "$SHIM_SLOW"' \
        '        [[ -n ${SHIM_FROM:-} && $line == "$SHIM_FROM"* ]] && line=$SHIM_TO' \
        '        printf '"'"'%s\n'"'"' "$line"' \
        '    done' \
        '}'
}
cat_shim >"$work/shim/psql"
chmod +x "$work/shim/psql"
export REAL_PSQL; REAL_PSQL=$(command -v psql)

for case in "idgen @taken|" "target @sequences|"; do
    read -r service from <<<"$case"
    begin "a command where an answer holds a number, $from"
    rm -f "$marker"
    before=$(state target)$(state idgen)
    PATH="$work/shim:$PATH" SHIM_SERVICE=$service SHIM_FROM=$from SHIM_TO="${from}apply[\$(touch $marker)]" copy --apply
    nothing_ran
    ok "says why" has "an answer was not as expected"
    ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
done

begin "one number given to every farmer"
run_sql target "ALTER TABLE g2p_register_farmers DROP CONSTRAINT g2p_register_farmers_functional_record_id_key"
before=$(state target)$(state idgen)
PATH="$work/shim:$PATH" SHIM_SERVICE=idgen SHIM_FROM='@new|' SHIM_TO='@new|7000000001' copy --apply
ok "exit status" eq "$status" 2
ok "says why" has "check failed, Farmer IDs that two farmers have: 1"
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"

# While one session works, the other waits in its transaction: longer than STATEMENT_TIMEOUT
# must not stop the run. The shim holds back one "done" answer: the target's after it compared
# (its third), and the generator's after it picked the numbers (its first).
for case in "target 3 the comparison on the target" "idgen 1 the picking of numbers in the generator"; do
    read -r service ready what <<<"$case"
    begin "$what outlasts STATEMENT_TIMEOUT"
    started=$SECONDS
    PATH="$work/shim:$PATH" SHIM_SERVICE=$service SHIM_SLOW_READY=$ready SHIM_SLOW=15 STATEMENT_TIMEOUT=10s copy --apply
    ok "it was slow" test "$((SECONDS - started))" -ge 15
    ok "goes through" has "Result: saved"
    ok "exit status" eq "$status" 0
    ok "no database error" lacks "SQLSTATE"
    ok "farmers written" eq "$(q target "$farmers")" 23
done

begin "the generator's commit is not confirmed"
PATH="$work/shim:$PATH" SHIM_SERVICE=idgen SHIM_LOSE_READY=3 WAIT_LIMIT=40 copy --apply
ok "exit status" eq "$status" 1
ok "not confirmed" has "NOT CONFIRMED"
ok "does not say nothing was saved" lacks "nothing was saved"
ok "the numbers are still counted" has "marked TAKEN in the ID generator: 40"
ok "and they are TAKEN" eq "$(q idgen "SELECT count(*) FROM id_pool_farmer WHERE status = 'TAKEN'")" 20
ok "no farmer written" eq "$(q target "$farmers")" 3
ok "the list is not marked saved" eq "$(grep -c "^# SAVED" "$ID_LIST")" 0

fi

if part 6; then
# --- the stream: what the load refuses -------------------------------------------------------
begin "the stream"
stream=$(export_stream | tr -d '\r')
ok "end mark" eq "$(printf '%s\n' "$stream" | tail -n 1 | cut -f1,2)" $'@end\t2'
total=$(printf '%s\n' "$stream" | wc -l)
ok "a count and hash per table" eq "$(printf '%s\n' "$stream" | cut -f1 | grep -c '^@hash$')" 10
ok "the two lists of tables are the same" eq "$(grep '^\\set [a-z_]* ' "$here/../sql/lists.sql")" \
    "$(grep -E '^\\set (selected|register_tables|copy_tables|left_tables|empty_columns|skip_columns) ' "$export_sql")"
refused() { # <what the output says> <stream>: exit 2, before any database is changed
    local before
    before=$(state target)$(state idgen)
    load_stream "$2" --apply
    ok "exit status" eq "$status" 2
    ok "says: $1" has "$1"
    ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
    ok "no row value shown" lacks "Secretname"
}
case_name="empty stream"; refused "the export stream is empty" ""
case_name="cut in the middle of a line"; refused "cut off" "${stream:0:$((${#stream} / 2))}"
case_name="cut at a line end"; refused "cut off" "$(printf '%s\n' "$stream" | head -n $((total / 2)))"$'\n'
case_name="cut in the end mark"; refused "changed" "${stream:0:$((${#stream} - 5))}"
case_name="a value changed"; refused "SHA-256" "${stream/Agricultural/Agriculturel}"
case_name="a line missing"; refused "lines are missing or added" "$(printf '%s\n' "$stream" | sed '3d')"
case_name="another version"; refused "another version" "${stream/$'@end\t2'/$'@end\t9'}"
case_name="CR line ends"; load_stream "${stream//$'\n'/$'\r\n'}"; ok "read all the same" eq "$status" 0

# --- the encrypted form, with a program standing in for ssh ------------------------------------
begin "encrypted"
MSYS2_ARG_CONV_EXCL='/CN=' openssl req -x509 -newkey rsa:3072 -nodes -days 1 -subj /CN=farmer-copy \
    -keyout "$(native "$work/key.pem")" -out "$(native "$work/cert.pem")" 2>/dev/null
encrypt() { openssl cms -encrypt -binary -aes-256-cbc -outform PEM "$(native "$work/cert.pem")"; }
decrypt() { openssl cms -decrypt -inform PEM -inkey "$(native "$work/key.pem")"; }
printf '%s\n' '#!/usr/bin/env bash' '# stands in for ssh: <host> <command>' 'shift' 'exec bash -c "$*"' >"$work/fake-ssh"
export_stream | encrypt >"$work/stream.pem"
size=$(wc -c <"$work/stream.pem")
ok "the encrypted stream is text" eq "$(head -n 1 "$work/stream.pem" | tr -d '\r')" "-----BEGIN CMS-----"
ok "and shows nothing" eq "$(grep -c -e Secretname -e g2p_register "$work/stream.pem")" 0
refused_file() { # <command that writes the damaged encrypted stream>
    local before
    before=$(state target)$(state idgen)
    "$@" >"$work/given"
    captured bash -c 'openssl cms -decrypt -inform PEM -inkey "$1" <"$2" | bash "$3" --apply' _ "$(native "$work/key.pem")" "$work/given" "$tool"
    ok "stopped" test "$status" -ne 0
    ok "the load refuses it" has "the export stream is"
    ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
    ok "no row value shown" lacks "Secretname"
}
cut_off() { head -c $((size / 2)) "$work/stream.pem"; }
changed() { head -c $((size / 2)) "$work/stream.pem"; printf 'AAAAAAAA'; tail -c +$((size / 2 + 9)) "$work/stream.pem"; }
case_name="encrypted and cut off"; refused_file cut_off
case_name="encrypted and changed"; refused_file changed
case_name="the pipe through two ssh, trial"
pipe() { # <source service> [load.sh options]
    local from=$1; shift
    bash "$work/fake-ssh" source-host "PGSERVICE=$from psql -X -q -A -t < '$export_sql' | openssl cms -encrypt -binary -aes-256-cbc -outform PEM '$(native "$work/cert.pem")'" |
        bash "$work/fake-ssh" target-host "openssl cms -decrypt -inform PEM -inkey '$(native "$work/key.pem")' | bash '$tool' $*"
}
before=$(state target)$(state idgen)
captured pipe source
ok "exit status" eq "$status" 0
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
ok "says so" has "Result: nothing was saved (trial run)"
case_name="the pipe, the source side fails"
captured pipe nowhere
ok "exit status is not 0" test "$status" -ne 0
ok "a clear line" has "the export stream is"
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
case_name="the pipe, saving"
captured pipe source --apply
ok "exit status" eq "$status" 0
ok "saved" eq "$(q target "$farmers")" 23

# --- stopped half way --------------------------------------------------------------------------
# Holds a lock that lets the target be read and not written, so that a real run stops between
# marking the numbers and writing the farmers.
hold_target() {
    ( admin -d target -c "BEGIN; LOCK TABLE g2p_register_farmers IN EXCLUSIVE MODE; SELECT pg_sleep(60)" >/dev/null 2>&1 ) &
    for _ in $(seq 1 50); do
        [[ $(q target "SELECT count(*) FROM pg_locks WHERE mode = 'ExclusiveLock' AND granted AND relation = 'g2p_register_farmers'::regclass") == 1 ]] && break
        sleep 0.2
    done
}
waiting() { q target "SELECT count(*) FROM pg_locks WHERE NOT granted"; }
release() {
    q target "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE query LIKE '%pg_sleep(60)%' AND pid <> pg_backend_pid()" >/dev/null
}
others_gone() { # no session of the tool is left on any database
    for _ in $(seq 1 75); do
        [[ $(q postgres "SELECT count(*) FROM pg_stat_activity WHERE datname IN ('target', 'idgen') AND pid <> pg_backend_pid()") == 0 ]] && return 0
        sleep 0.2
    done
    return 1
}
for signal in KILL TERM INT; do
    begin "stopped by $signal half way through a real run"
    before=$(state target)$(state idgen)
    export_stream >"$work/stream"
    hold_target
    # job control, so that a background job gets INT like a terminal's
    set -m
    LOCK_TIMEOUT=30s bash "$tool" --apply <"$work/stream" >"$work/killed.log" 2>&1 &
    pid=$!
    set +m
    for _ in $(seq 1 100); do [[ $(waiting) != 0 ]] && break; sleep 0.2; done
    ok "it was half way" test "$(waiting)" != 0
    kill -s "$signal" "$pid"
    wait "$pid" 2>/dev/null
    release
    ok "its sessions end" others_gone
    ok "nothing saved, numbers free" eq "$before" "$(state target)$(state idgen)"
    wait
done

begin "no answer in time"
before=$(state target)$(state idgen)
hold_target
LOCK_TIMEOUT=60s WAIT_LIMIT=4 copy --apply
ok "exit status" eq "$status" 1
ok "says so" has "no answer within 4s, giving up"
release
ok "its sessions end" others_gone
ok "nothing saved" eq "$before" "$(state target)$(state idgen)"
wait

begin "no file in the temporary folder"
ok "no here-document or temporary file in the tool" bash -c '! grep -nE "<<|mktemp" "$1"' _ "$tool"
if command -v powershell >/dev/null; then
    # Windows: the system reports every file created, however briefly it lives.
    watched() { # <command...>: the names of files created in $work/tmp while it ran
        mkdir -p "$work/tmp"
        rm -f "$work/watch.ready" "$work/watch.stop"
        powershell -NoProfile -Command "\$w = New-Object IO.FileSystemWatcher '$(native "$work/tmp")'; \$w.IncludeSubdirectories = \$true
            \$e = Register-ObjectEvent \$w Created -SourceIdentifier c; \$w.EnableRaisingEvents = \$true
            New-Item -ItemType File '$(native "$work/watch.ready")' | Out-Null
            while (-not (Test-Path '$(native "$work/watch.stop")')) { Start-Sleep -Milliseconds 100 }
            Start-Sleep -Milliseconds 500
            Get-Event -SourceIdentifier c -ErrorAction SilentlyContinue | ForEach-Object { \$_.SourceEventArgs.Name }" >"$work/created" 2>&1 &
        for _ in $(seq 1 100); do [[ -e $work/watch.ready ]] && break; sleep 0.2; done
        TMPDIR=$work/tmp TMP=$(native "$work/tmp") TEMP=$(native "$work/tmp") "$@" >/dev/null 2>&1
        : >"$work/watch.stop"
        wait
        tr -d '\r' <"$work/created"
    }
    # the watcher works: a large here-document does make a file
    output=$(watched bash -c 'x=$(head -c 200000 /dev/zero | tr "\0" a); cat >/dev/null <<<"$x"')
    ok "the watcher sees a temporary file" test -n "$output"
    output=$(watched bash -c 'PGSERVICE=source psql -X -q -A -t <"$1" | bash "$2" --apply' _ "$export_sql" "$tool")
    ok "the copy saved" eq "$(q target "$farmers")" 23
    ok "no file was created" eq "$output" ""
else
    printf 'SKIP the temporary-folder watch: it needs Windows PowerShell\n'
fi

fi
printf '\n%s checks passed, %s failed\n' "$passed" "$failures"
((failures == 0))
