#!/usr/bin/env bash
# Step 2, run beside the target:  <the stream of export.sql> | load.sh [--apply]
# A trial run unless --apply is given. See README.md.
#
# Farmer rows are kept in this shell's memory and reach psql through pipes only: no file, no
# command argument, no environment variable. That is why there is no here-document here. The
# one file written is the list of old and new Farmer IDs (ID_LIST, with --apply).
set +x
set +o history
set -euo pipefail
# cd must go where the path says: the check of the folder of ID_LIST depends on it
unset CDPATH

usage() {
    printf '%s\n' \
        "usage: <export stream> | load.sh [--apply] [--no-scores] [--allow-shared-phone] [--accept-reserved]" \
        "  settings (environment): TARGET_SERVICE, IDGEN_SERVICE: service names in PGSERVICEFILE" \
        "  ID_LIST: a new file for the list of old and new Farmer IDs; a real run needs it" \
        "  optional: MDS_SERVICE, LOCK_TIMEOUT (5s), STATEMENT_TIMEOUT (60s), RUN_LIMIT (900), WAIT_LIMIT (300)"
}

apply=0 scores=1 shared_phone=0 accept_reserved=0
for argument in "$@"; do
    case $argument in
        --apply) apply=1 ;;
        --no-scores) scores=0 ;;
        --allow-shared-phone) shared_phone=1 ;;
        --accept-reserved) accept_reserved=1 ;;
        -h | --help) usage; exit 0 ;;
        *) usage >&2; exit 64 ;;
    esac
done
: "${TARGET_SERVICE:?set TARGET_SERVICE}" "${IDGEN_SERVICE:?set IDGEN_SERVICE}"
MDS_SERVICE=${MDS_SERVICE:-}
id_list=${ID_LIST:-}

export PSQL_HISTORY=/dev/null PGCLIENTENCODING=UTF8 PGAPPNAME=farmer-copy PGCONNECT_TIMEOUT=15
tool=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
sql=$tool/sql
# Between its turns a session waits idle in its transaction, while the other one works. The longest
# it may, idle_timeout, is its whole life: it never ends a run that the two limits below allow.
# No psql outlives RUN_LIMIT and no wait for an answer outlasts WAIT_LIMIT (seconds): a run can
# give up, never hang while it holds locks.
run_limit=${RUN_LIMIT:-900} wait_limit=${WAIT_LIMIT:-300}
run_psql=(timeout --foreground -k 5 "$run_limit" psql)
options=(-X -w -q -A -t -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate -v SHOW_CONTEXT=never
    -v "lock_timeout=${LOCK_TIMEOUT:-5s}" -v "statement_timeout=${STATEMENT_TIMEOUT:-60s}" -v "idle_timeout=${run_limit}s")

SECONDS=0
stops=() clashes=() counts=() emptied=() left=() numbers=() needs=()
used=() fresh=() list=()
unused=0 listed=0 nofr=0
versions=0 queued=0 reserved=0 taken=0 sequences=0 need=0
master_data="not checked (MDS_SERVICE is not set)"
target_in='' target_out='' idgen_in='' idgen_out=''
outcome="nothing was saved"
mode="trial run (nothing is saved)"
((apply)) && mode="real run (--apply: saves)"

say() { printf '%s\n' "$*"; }


# Database messages can quote row values: only the error code is ever shown.
database_error() { # <which database> <psql output>
    local line shown=0
    while IFS= read -r line; do
        line=${line%$'\r'}
        if [[ $line =~ (ERROR|FATAL|PANIC):\ \ ([0-9A-Z]{5})$ ]]; then
            say "$1: database error, SQLSTATE ${BASH_REMATCH[2]}" >&2
            shown=1
        fi
    done < <(printf '%s\n' "$2")
    ((shown)) || say "$1: psql could not connect or stopped (details withheld)" >&2
}

summary() {
    local line name read new same changed
    say ""
    say "Farmer copy, mode: $mode"
    if ((${#counts[@]})); then
        say "Rows per table: read / new / already there / changed on the target (left as they are)"
        for line in "${counts[@]}"; do
            IFS='|' read -r name read new same changed < <(printf '%s\n' "$line")
            say "  $name: $read / $new / $same / $changed"
        done
    fi
    if ((${#clashes[@]})); then
        say "Clashes with records of the target:"
        for line in "${clashes[@]}"; do say "  ${line%|*}: ${line##*|}"; done
    fi
    if ((${#emptied[@]})); then
        say "Written empty:"
        for line in "${emptied[@]}"; do say "  ${line%|*}: ${line##*|}"; done
        say "History versions that will not show on the history page: $versions"
    fi
    if ((${#left[@]})); then
        say "Left out:"
        for line in "${left[@]}"; do say "  ${line%|*}: ${line##*|}"; done
    fi
    ((nofr)) && say "History versions with no Farmer ID of FR- (empty or temporary), copied as they are: $nofr"
    ((${#counts[@]})) && say "New Farmer IDs taken from the ID generator: ${#fresh[@]}"
    ((unused)) && say "Farmer numbers already TAKEN that no record of the target holds: $unused"
    ((listed)) && say "List of old and new Farmer IDs, in the file named by ID_LIST: $listed lines"
    ((${#counts[@]})) && say "Completion score requests queued: $queued"
    ((${#counts[@]})) && say "Farmer and household numbers marked TAKEN in the ID generator: $reserved"
    ((sequences)) && say "Target columns that take a sequence number (a sequence moves even in a trial run): $sequences"
    say "Master Data ids: $master_data"
    if ((${#stops[@]})); then
        say "Stopped because:"
        for line in "${stops[@]}"; do say "  $line"; done
    fi
    say "Time taken: ${SECONDS}s"
    say "Result: $outcome"
}

finish() { # <exit code>
    trap '' INT TERM HUP
    # No commit is sent here: whatever is open rolls back when its session ends.
    [[ -n $target_in ]] && { exec {target_in}>&-; } 2>/dev/null
    [[ -n $idgen_in ]] && { exec {idgen_in}>&-; } 2>/dev/null
    kill $(jobs -p) 2>/dev/null || true
    summary
    exit "$1"
}
trap '' PIPE
trap 'finish 130' INT TERM HUP

# Every number from a database is digits or the run stops: Bash arithmetic would run a command
# written inside one. Lines that go on to another psql are held to their exact shape.
n='(0|[1-9][0-9]*)'
tab=$'\t'
plain='[^[:cntrl:]]'
number() { [[ $1 =~ ^$n$ ]]; }
shaped() { # <the line's value> <pattern of the whole value>
    [[ $1 =~ ^$2$ ]]
}
unexpected() { say "$1: an answer was not as expected (withheld), giving up" >&2; return 1; }

# Reads one session's answer up to its marker, sorting the lines it knows. Anything else
# (which could quote a row) is never shown.
answer() { # <which database> <fd>
    local line value other='' status
    while :; do
        # -t also keeps Bash from a blocking read, which stalls a new session on Git Bash.
        status=0
        IFS= read -t "$wait_limit" -r -u "$2" line || status=$?
        if ((status > 128)); then
            say "$1: no answer within ${wait_limit}s, giving up" >&2
            return 1
        fi
        ((status == 0)) || break
        line=${line%$'\r'}
        value=${line#*|}
        case $line in
            @@ready) return 0 ;;
            '@stop|'*) stops+=("${line#*|}") ;;
            '@clash|'*) shaped "$value" "[A-Za-z ]+\|$n" || { unexpected "$1"; return 1; }; clashes+=("$value") ;;
            '@count|'*) shaped "$value" "[a-z0-9_]+(\|$n){4}" || { unexpected "$1"; return 1; }; counts+=("$value") ;;
            '@emptied|'*) shaped "$value" "[a-z0-9_]+\|$n" || { unexpected "$1"; return 1; }; emptied+=("$value") ;;
            '@left|'*) shaped "$value" "$plain*\|$n" || { unexpected "$1"; return 1; }; left+=("$value") ;;
            '@number|'*)
                shaped "$value" "(farmer|household)$tab[0-9]{10}$tab(true|false)" || { unexpected "$1"; return 1; }
                numbers+=("$value") ;;
            '@md|'*)
                shaped "$value" "$plain+$tab$plain*$tab$plain*" || { unexpected "$1"; return 1; }
                needs+=("${value//\\/\\\\}") ;;  # COPY reads a backslash as an escape
            '@used|'*) shaped "$value" '[0-9]{10}' || { unexpected "$1"; return 1; }; used+=("$value") ;;
            '@new|'*) shaped "$value" '[0-9]{10}' || { unexpected "$1"; return 1; }; fresh+=("$value") ;;
            '@unused|'*) number "$value" || { unexpected "$1"; return 1; }; unused=$value ;;
            '@list|'*) shaped "$value" "FR-[0-9]{10,}${tab}FR-[0-9]{10}" || { unexpected "$1"; return 1; }; list+=("$value") ;;
            '@need|'*) number "$value" || { unexpected "$1"; return 1; }; need=$value ;;
            '@nofr|'*) number "$value" || { unexpected "$1"; return 1; }; nofr=$value ;;
            '@versions|'*) number "$value" || { unexpected "$1"; return 1; }; versions=$value ;;
            '@queued|'*) number "$value" || { unexpected "$1"; return 1; }; queued=$value ;;
            '@sequences|'*) number "$value" || { unexpected "$1"; return 1; }; sequences=$value ;;
            '@taken|'*) number "$value" || { unexpected "$1"; return 1; }; taken=$((taken + value)) ;;
            '@reserved|'*) number "$value" || { unexpected "$1"; return 1; }; reserved=$((reserved + value)) ;;
            *) other+="$line"$'\n' ;;
        esac
    done
    database_error "$1" "$other"
    return 1
}
# Both are only used before anything is committed: what the generator marked is rolled back.
failed() { reserved=0; fresh=(); outcome="nothing was saved (an error stopped the run)"; finish 1; }
stop_if_needed() { ((${#stops[@]} == 0)) || { reserved=0; fresh=(); outcome="nothing was saved"; finish 2; }; }
to_target() { cat "$sql/$1" >&"$target_in" || true; }
to_idgen() { cat "$sql/$1" >&"$idgen_in" || true; }

say "Farmer copy, mode: $mode"


# A real run takes the old IDs off the records, so the list of old and new must have a place.
if ((apply)); then
    if [[ -z $id_list ]]; then
        stops+=("a real run needs ID_LIST, a new file for the list of old and new Farmer IDs")
    else
        folder=.
        [[ $id_list == */* ]] && folder=${id_list%/*}/
        if [[ ! -d $folder || ! -w $folder ]]; then
            stops+=("the folder of ID_LIST is not there or cannot be written")
        # -P follows links, so a link into the tool folder is seen too
        elif [[ $(cd -- "$folder" && pwd -P)/ == "$tool/"* ]]; then
            stops+=("ID_LIST is inside the folder of the tool, which the clean-up deletes")
        fi
    fi
    stop_if_needed
fi

# 1. The whole stream, read into memory and checked before any database is touched.
format=2
refuse() { stops+=("the export stream is $*"); finish 2; }
[[ ! -t 0 ]] || { say "no export stream: pipe the output of export.sql into this script" >&2; exit 64; }
data=$(tr -d '\r')
[[ -n $data ]] || refuse "empty"
# The lines go to psql as COPY data; one that starts with a backslash would be a psql command.
[[ $data != \\* && $data != *$'\n\\'* ]] || refuse "refused: a line starts with a backslash"
last=${data##*$'\n'}
[[ $last == @end$'\t'* ]] || refuse "cut off: it has no end mark"
IFS=$'\t' read -r _ version rows lines sum < <(printf '%s\n' "$last")
[[ $version == "$format" ]] || refuse "from another version of the tool"
number "$rows" && number "$lines" || refuse "changed: the counts in the end mark are not numbers"
[[ $data == *$'\n'* ]] || refuse "cut off or changed: it holds only the end mark"
data=${data%$'\n'*}
[[ $(printf '%s\n' "$data" | wc -l) -eq $lines ]] 2>/dev/null || refuse "cut off or changed: lines are missing or added"
found=$(printf '%s\n' "$data" | sha256sum)
[[ ${found%% *} == "$sum" ]] || refuse "changed: its SHA-256 does not match the end mark"
say "Export stream: complete, $rows rows"

# 2. The target's transaction: load and check.
coproc TARGET { PGSERVICE=$TARGET_SERVICE "${run_psql[@]}" "${options[@]}" -v "queue_scores=$scores" \
    -v "check_master_data=$([[ -n $MDS_SERVICE ]] && printf 1 || printf 0)" -v "write_list=$apply" 2>&1; }
exec {target_out}<&"${TARGET[0]}" {target_in}>&"${TARGET[1]}"
to_target lists.sql
to_target target_load.sql
printf '%s\n' "$data" >&"$target_in" || true
printf '%s\n' '\.' >&"$target_in" || true
unset data last found
to_target target_schema.sql
answer target "$target_out" || failed
stop_if_needed
to_target target_rows.sql
answer target "$target_out" || failed
stop_if_needed

if ((apply && need)) && [[ -e $id_list || -L $id_list ]]; then
    stops+=("the file named by ID_LIST exists already; it is never overwritten")
    stop_if_needed
fi

# 3. The ID generator: take the new Farmer numbers, and keep the transaction open.
# the new session must not hold the pipes of the target session
coproc IDGEN { exec {target_in}>&- {target_out}<&-; PGSERVICE=$IDGEN_SERVICE "${run_psql[@]}" "${options[@]}" 2>&1; } 2>/dev/null
exec {idgen_out}<&"${IDGEN[0]}" {idgen_in}>&"${IDGEN[1]}"
to_idgen idgen_load.sql
((${#used[@]})) && { printf '%s\n' "${used[@]}" >&"$idgen_in" || true; }
printf '%s\n' '\.' "\\set need $need" >&"$idgen_in" || true
to_idgen idgen_new.sql
answer "ID generator" "$idgen_out" || failed
((${#fresh[@]} == need)) || stops+=("the ID generator has too few free Farmer numbers: needed $need, free ${#fresh[@]}")
stop_if_needed

# 4. Compare with the target.
to_target target_new.sql
((need)) && { printf '%s\n' "${fresh[@]}" >&"$target_in" || true; }
printf '%s\n' '\.' >&"$target_in" || true
to_target target_compare.sql
answer target "$target_out" || failed
for line in "${clashes[@]}"; do
    name=${line%|*} count=${line##*|}
    ((count == 0)) && continue
    [[ $name == "phone number" ]] && ((shared_phone)) && continue
    stops+=("$name already used by another record on the target: $count")
done
stop_if_needed
# 5. Master Data ids, when its connection is given.
if [[ -n $MDS_SERVICE ]]; then
    if ! found=$( {
        cat "$sql/master_data.sql"
        ((${#needs[@]})) && printf '%s\n' "${needs[@]}"
        printf '%s\n' '\.'
        cat "$sql/master_data_check.sql"
    } | PGSERVICE=$MDS_SERVICE "${run_psql[@]}" "${options[@]}" 2>&1); then
        database_error "Master Data" "$found"
        failed
    fi
    [[ ${found//$'\r'/} == *@@ready ]] || { database_error "Master Data" "$found"; failed; }
    master_data="checked, none missing"
    while IFS= read -r line; do
        line=${line%$'\r'}
        [[ $line == '@stop|'* ]] && { stops+=("${line#*|}"); master_data="checked, some missing"; }
    done < <(printf '%s\n' "$found")
    stop_if_needed
fi
needs=()

# 6. Reserve the other numbers that are copied.
to_idgen idgen_numbers.sql
((${#numbers[@]})) && { printf '%s\n' "${numbers[@]}" >&"$idgen_in" || true; }
printf '%s\n' '\.' >&"$idgen_in" || true
to_idgen idgen_reserve.sql
answer "ID generator" "$idgen_out" || failed
if ((taken > 0 && !accept_reserved)); then
    stops+=("numbers already TAKEN in the ID generator with no record on the target: $taken (see README, --accept-reserved)")
fi
stop_if_needed
reserved=$((reserved + ${#fresh[@]}))

# 7. Write and verify on the target.
to_target target_apply.sql
answer target "$target_out" || failed
stop_if_needed

# 8. The list, before anything is committed: there is no saved copy without it. Owner only, and
# noclobber: a file that is there is never written over.
if ((apply && ${#list[@]})); then
    if ! (umask 077; set -C; printf '# old Farmer ID, new Farmer ID. Valid only if the last line is: # SAVED\n' >"$id_list") 2>/dev/null; then
        stops+=("the file named by ID_LIST could not be created")
    elif ! printf '%s\n' "${list[@]}" 2>/dev/null >>"$id_list"; then
        rm -f -- "$id_list"
        stops+=("the list could not be written to the file named by ID_LIST")
    fi
    stop_if_needed
    listed=${#list[@]}
fi

# 9. Keep or discard. The generator commits first: if the target's commit then fails, numbers
# stay TAKEN with no farmer, which is harmless; the other order could give a number out twice.
if ((apply)); then
    say "Saving."
    outcome="NOT CONFIRMED; the numbers may stay TAKEN. Do a trial run to see what is there"
    printf '%s\n' 'COMMIT;' "SELECT '@@ready';" >&"$idgen_in" || true
    # a lost confirmation does not mean a lost commit: the NOT CONFIRMED wording and the count stay
    answer "ID generator" "$idgen_out" || finish 1
    printf '%s\n' 'COMMIT;' "SELECT '@@ready';" >&"$target_in" || true
    if ! answer target "$target_out"; then
        outcome="NOT CONFIRMED on the target; the numbers stay TAKEN. Do a trial run to see what is there"
        finish 1
    fi
    outcome="saved"
    # only now is the list marked valid: whatever stops a run before this leaves it unmarked
    if ((listed)) && ! printf '# SAVED\n' 2>/dev/null >>"$id_list"; then
        outcome="saved; the list could not be marked: add the line # SAVED to the file named by ID_LIST"
    fi
else
    printf '%s\n' 'ROLLBACK;' "SELECT '@@ready';" >&"$target_in" || true
    answer target "$target_out" || failed
    printf '%s\n' 'ROLLBACK;' "SELECT '@@ready';" >&"$idgen_in" || true
    answer "ID generator" "$idgen_out" || failed
    outcome="nothing was saved (trial run)"
fi
finish 0
