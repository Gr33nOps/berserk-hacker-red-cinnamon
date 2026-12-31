#!/bin/bash
# compact weather: temp + condition + humidity via wttr.in (auto location)
# The last good answer is reused when the laptop is offline.
cache="${XDG_CACHE_HOME:-$HOME/.cache}/hacker-widgets/weather"
out="$(curl -sf --max-time 4 "https://wttr.in/?format=%t+%C+%h" 2>/dev/null)"
if [ -n "$out" ]; then
  mkdir -p "${cache%/*}" && printf '%s\n' "$out" > "$cache"
  printf '%s\n' "$out"
elif [ -s "$cache" ] && [ -n "$(find "$cache" -mmin -360 2>/dev/null)" ]; then
  cat "$cache"
else
  echo "n/a"
fi
