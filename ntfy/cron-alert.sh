#!/bin/bash
# Runs a command, and sends its last lines as an urgent message if it fails. Silent when all is well.
# The whole output always goes to the journal: journalctl -t cron-<name>
#
#   cron-alert.sh <name> <command> [arguments...]
#
# The last lines end up on a lock screen: do not use it for commands that print secrets.
NAME=${1:?name missing}; shift
LOG=$(mktemp); trap 'rm -f "$LOG"' EXIT
"$@" >"$LOG" 2>&1; RC=$?
logger -t "cron-$NAME" <"$LOG"
if [ "$RC" -ne 0 ]; then
  logger -t "cron-$NAME" "exit $RC"
  TEXT=$(printf 'Exit code %s on %s. Last lines:\n\n%s\n\njournalctl -t cron-%s' \
    "$RC" "$(hostname)" "$(tail -n 15 "$LOG" | tail -c 3000)" "$NAME")
  "$(dirname "$0")/notify.sh" -p urgent "Cron job failed: $NAME" "$TEXT" \
    || logger -t "cron-$NAME" "message could not be sent"
fi
exit "$RC"
