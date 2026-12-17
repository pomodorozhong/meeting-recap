#!/bin/bash
# The one way to start the app from the command line: builds it, then opens it.
#
#   app/scripts/run.sh
#
# It opens the app through Finder instead of `open`, so the app doesn't belong to the terminal that started it. T3 Code
# kills apps started from its terminals and agents about two minutes later (launchd logs "SIGKILL | sent by T3 Code").
set -euo pipefail
cd "$(dirname "$0")/.."

# If a copy is running, bring it to the front and stop, before building: never quit it from here, since it may be
# recording. Activating by process ID can't launch anything, unlike telling the app by its bundle ID.
pids="$(pgrep -x MeetingRecap || true)"
if [[ -n "$pids" ]]; then
    echo "Meeting Recap is already running:"
    for pid in $pids; do echo "  $(ps -o command= -p "$pid" | sed 's|/Contents/MacOS/.*||')"; done
    echo "Quit it (Command-Q) and run this again to build and open this checkout's copy."
    first="${pids%%$'\n'*}"
    osascript -e 'on run argv' \
        -e 'tell application "System Events" to set frontmost of (first process whose unix id is (item 1 of argv as integer)) to true' \
        -e 'end run' "$first" >/dev/null 2>&1 || true
    exit 0
fi

MEETING_RECAP_RUN=1 scripts/bundle.sh
app="$PWD/.build/MeetingRecap.app"

# Make the file reference here, before the tell block: inside it, Finder is asked to resolve `POSIX file` itself and
# fails with -1728.
if ! err="$(osascript -e 'on run argv' -e 'set f to POSIX file (item 1 of argv) as alias' \
    -e 'tell application "Finder" to open f' -e 'end run' "$app" 2>&1 >/dev/null)"; then
    echo "Couldn't ask Finder to open the app: $err" >&2
    if [[ "$err" == *-1743* ]]; then
        echo "macOS didn't let the terminal's app control Finder. Allow it in" >&2
        echo "System Settings > Privacy & Security > Automation, then run this again." >&2
    fi
    echo "Or open this in Finder by hand:" >&2
    echo "  $app" >&2
    exit 1
fi

# Finder reports success once it accepts the request, so wait for the app to show up before saying it opened.
for _ in {1..20}; do
    if pgrep -x MeetingRecap >/dev/null; then
        echo "opened $app"
        exit 0
    fi
    sleep 0.5
done
echo "Finder accepted the request, but Meeting Recap didn't start within 10 seconds. Try opening this in Finder:" >&2
echo "  $app" >&2
exit 1
