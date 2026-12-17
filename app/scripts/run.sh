#!/bin/bash
# The one way to start the app from the command line: builds it, then opens it.
#
#   app/scripts/run.sh
#
# It opens the app through Finder instead of `open`, so the app doesn't belong to the terminal that started it. T3 Code
# kills apps started from its terminals and agents about two minutes later (launchd logs "SIGKILL | sent by T3 Code").
set -euo pipefail
cd "$(dirname "$0")/.."

scripts/bundle.sh
app="$PWD/.build/MeetingRecap.app"

running="$(pgrep -f 'MeetingRecap.app/Contents/MacOS/MeetingRecap' | head -n 1 || true)"
if [[ -n "$running" ]]; then
    # Never quit it from here: it may be recording.
    echo "Meeting Recap is already running ($(ps -o command= -p "$running" | sed 's|/Contents/MacOS/.*||'))."
    echo "Quit it (Command-Q) and run this again to open the build just made."
    osascript -e 'tell application id "local.meeting-recap.app" to activate'
    exit 0
fi
osascript -e "tell application \"Finder\" to open POSIX file \"$app\"" >/dev/null
echo "opened $app"
