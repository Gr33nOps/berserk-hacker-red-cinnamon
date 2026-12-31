#!/usr/bin/env bash
set -Eeuo pipefail

export DISPLAY="${DISPLAY:-:0}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/berserk-hacker-red-cinnamon/conky.conf"
LOG_DIR="${XDG_RUNTIME_DIR:-/tmp}/hacker-widgets"
mkdir -p "$LOG_DIR"

# At login this can start before the X server is ready.
for _ in $(seq 1 60); do
    displays=$(xrandr --query 2>/dev/null) && break
    sleep 0.5
done
[[ -n ${displays:-} ]] || { printf 'X display %s is not available\n' "$DISPLAY" >&2; exit 1; }

# Use the primary monitor, not the combined size of every connected display.
geometry=$(awk '
    / connected/ {
        for (i = 3; i <= NF; i++)
            if ($i ~ /^[0-9]+x[0-9]+[+][0-9]+[+][0-9]+$/) {
                if (first == "") first = $i
                if ($3 == "primary") primary = $i
                break
            }
    }
    END { print (primary != "" ? primary : first) }' <<< "$displays")
IFS='x+' read -r screen_width screen_height screen_x screen_y <<< "${geometry:-1366x768+0+0}"
panel_height=36
conky_width=330
conky_height=486
conky_x=$((screen_x + screen_width - conky_width - 24))
conky_y=$((screen_y + panel_height + (screen_height - panel_height - conky_height) / 2))

# Pick the network interface on every start, so moving between Wi-Fi and a
# cable does not leave the graphs on the wrong one.
net_iface=$(ip route show default 2>/dev/null |
    awk '{for (i = 1; i < NF; i++) if ($i == "dev") {print $(i + 1); exit}}')
if [[ -z $net_iface ]]; then
    for candidate in /sys/class/net/*/wireless /sys/class/net/*/device; do
        [[ -e $candidate ]] || continue
        candidate=${candidate%/*}
        net_iface=${candidate##*/}
        break
    done
fi
battery=BAT0
for candidate in /sys/class/power_supply/BAT*; do
    [[ -e $candidate ]] && battery=${candidate##*/} && break
done
sed -e "s/__NET_IFACE__/${net_iface:-lo}/g" -e "s/__BATTERY__/$battery/g" "$CONFIG" > "$LOG_DIR/conky.conf"

conky -c "$LOG_DIR/conky.conf" >"$LOG_DIR/wd-conky.log" 2>&1 &
conky_pid=$!
trap 'kill "$conky_pid" 2>/dev/null || true' EXIT INT TERM

conky_id=""
for _ in $(seq 1 60); do
    kill -0 "$conky_pid" 2>/dev/null || wait "$conky_pid"
    conky_id=$(wmctrl -lpx 2>/dev/null | awk '$4 == "Conky.Conky" {print $1; exit}')
    [[ -n $conky_id ]] && break
    sleep 0.2
done

if [[ -n $conky_id ]]; then
    sleep 1
    xdotool set_window --name WD_CONKY --class WD_CONKY "$conky_id"
    xdotool windowsize "$conky_id" "$conky_width" "$conky_height"
    wmctrl -i -r "$conky_id" -b add,sticky,skip_taskbar,skip_pager
    for _ in 1 2 3; do
        xdotool windowmove "$conky_id" "$conky_x" "$conky_y"
        sleep 0.5
    done
else
    printf 'Conky window was not found for placement\n' >&2
fi

wait "$conky_pid"
