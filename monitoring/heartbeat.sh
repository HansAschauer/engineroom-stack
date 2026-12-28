#!/bin/sh
# Runs a command, and calls a heartbeat address if it succeeded. If the calls stop, the service behind the address raises the
# alarm: because the command fails, because it never started, or because the whole machine is gone.
#
#   heartbeat.sh <file with the address> <command> [arguments...]
#
# The address is a secret (whoever has it can say "all is well"), so it is read from a file and never printed.
# Exits with the exit code of the command, so it can stand behind cron-alert.sh.
FILE=${1:?file with the address missing}; shift
[ $# -gt 0 ] || { echo "heartbeat.sh: command missing" >&2; exit 2; }
"$@"; RC=$?
[ "$RC" -eq 0 ] || exit "$RC"
URL=$(head -n 1 "$FILE") && [ -n "$URL" ] || { echo "heartbeat.sh: no address in $FILE" >&2; exit 0; }
# Through standard input (-K -), so that the address does not show up in the list of processes
ANSWER=$(printf 'url = "%s"\n' "$URL" | curl -fsS --max-time 10 --retry 3 -K - 2>/dev/null) \
  || { echo "heartbeat.sh: the call failed" >&2; exit 0; }
# healthchecks.io says "OK (not found)", with status 200, if it does not know the address
[ "$ANSWER" = OK ] || echo "heartbeat.sh: unexpected answer '$(printf %s "$ANSWER" | head -c 100)', is the address right?" >&2
exit 0
