#!/usr/bin/env bash
# Run the left-hand desktop widgets (Matrix rain, music, daily quote) in the
# foreground so hacker-widgets.service can restart them if one ever crashes.
# Conky has its own service, hacker-conky.service.
set -Eeuo pipefail

export DISPLAY="${DISPLAY:-:0}"
WIDGET_ROOT="$HOME/.local/lib/berserk-hacker-red-cinnamon/widgets/scripts"

# Earlier releases left detached copies behind; never run two sets.
for widget in matrix music quote; do
    pkill -f "^python3 .*/${widget}-widget.py\$" 2>/dev/null || true
done

for widget in matrix music quote; do
    "$WIDGET_ROOT/${widget}-widget.py" &
done

# Any exit is unexpected. Fail so systemd restarts the complete set.
wait -n || true
printf 'a desktop widget stopped; restarting the set\n' >&2
exit 1
