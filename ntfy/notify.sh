#!/bin/sh
# Sends a push message through your own ntfy. Topic and token come from .env in the same directory.
#
#   notify.sh [-p urgent|high|default|low|min] "Title" ["Text"]
#   some-command || /path/to/stack/ntfy/notify.sh -p urgent "some-command failed"
set -eu
. "$(cd "$(dirname "$0")" && pwd)/.env"
PRIORITY=high
if [ "${1:-}" = "-p" ]; then PRIORITY=$2; shift 2; fi
TITLE=${1:?title missing}
TEXT=${2:-$TITLE}
# The token goes through standard input (-H @-), so that it does not show up in the list of processes
printf 'Authorization: Bearer %s\n' "$NTFY_TOKEN" | curl -fsS -o /dev/null --max-time 20 --retry 3 \
  -H @- -H "Title: $TITLE" -H "Priority: $PRIORITY" \
  --data-raw "$TEXT" "https://ntfy.$DOMAIN/$NTFY_TOPIC"
