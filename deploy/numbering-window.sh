#!/usr/bin/env bash
# Gen2's background work (farmer and household numbers, completion scores) during the migration window:
# show it, raise it, put it back. See docs/production-run.md.
#
#   deploy/numbering-window.sh <namespace> status
#   deploy/numbering-window.sh <namespace> raise [round size, default 1000] [worker pods, default 4]
#   deploy/numbering-window.sh <namespace> restore
#
# Round size: REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS on the registry's Celery beat deployment, the most
# rows the beat hands to the workers from each queue every 20 seconds (4 by default). Worker pods: the replicas
# of the Celery worker deployment (4 processes each).
#
# raise writes the values it changes to numbering-window-<namespace>.saved; restore puts them back and removes
# the file. A kubectl change lasts until the registry's next Helm upgrade: on production the registry team sets
# the same two values in its Helm release instead (registry.celeryBeat.envVars.REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS
# and registry.celeryWorker.replicaCount). The beat itself always stays at one pod: two beats hand out the same rows.
set -euo pipefail

usage() { sed -n '5,7p' "$0" | sed 's/^# *//' >&2; }
[ $# -ge 2 ] || { usage; exit 2; }
NS=$1 ACTION=$2
K="${KUBECTL:-kubectl} -n $NS"
ENV=REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS
SAVED="numbering-window-$NS.saved"

find_deploy() { $K get deploy -o name | sed 's|.*/||' | grep -E -- "$1" | head -1 || true; }
BEAT=$(find_deploy 'celery-beat')
WORKER=$(find_deploy 'celery-worker')
if [ -z "$BEAT" ] || [ -z "$WORKER" ]; then
  echo "no Celery beat or worker deployment in namespace $NS" >&2
  exit 1
fi

round_size() { $K get deploy "$BEAT" -o jsonpath="{.spec.template.spec.containers[0].env[?(@.name=='$ENV')].value}"; }
replicas() { $K get deploy "$1" -o jsonpath='{.spec.replicas}'; }
ready() { $K get deploy "$1" -o jsonpath='{.status.readyReplicas}'; }

show() {
  echo "round size ($ENV on $BEAT): $(round_size)"
  echo "worker pods ($WORKER): $(replicas "$WORKER") wanted, $(ready "$WORKER") ready, 4 processes each by default"
  echo "beat pods ($BEAT): $(replicas "$BEAT") (0 = paused)"
}

wait_for() {
  [ "$(replicas "$1")" = 0 ] || $K rollout status deploy/"$1" --timeout=300s >/dev/null
}

case "$ACTION" in
  status)
    show
    ;;
  raise)
    ROUND=${3:-1000} PODS=${4:-4}
    if [ -e "$SAVED" ]; then
      echo "$SAVED exists: already raised, restore first" >&2
      exit 1
    fi
    printf 'ROUND=%s\nPODS=%s\n' "$(round_size)" "$(replicas "$WORKER")" > "$SAVED"
    $K set env deploy/"$BEAT" "$ENV=$ROUND" >/dev/null
    $K scale deploy/"$WORKER" --replicas="$PODS" >/dev/null
    wait_for "$WORKER"
    wait_for "$BEAT"
    echo "raised; before: $(tr '\n' ' ' < "$SAVED")(kept in $SAVED)"
    show
    ;;
  restore)
    if [ ! -e "$SAVED" ]; then
      echo "no $SAVED here: nothing to restore" >&2
      exit 1
    fi
    ROUND=$(sed -n 's/^ROUND=//p' "$SAVED")
    PODS=$(sed -n 's/^PODS=//p' "$SAVED")
    if [ -n "$ROUND" ]; then
      $K set env deploy/"$BEAT" "$ENV=$ROUND" >/dev/null
    else
      $K set env deploy/"$BEAT" "$ENV-" >/dev/null  # it was not set: the registry's default again
    fi
    $K scale deploy/"$WORKER" --replicas="${PODS:-1}" >/dev/null
    wait_for "$WORKER"
    wait_for "$BEAT"
    rm "$SAVED"
    echo "restored"
    show
    ;;
  *)
    usage
    exit 2
    ;;
esac
