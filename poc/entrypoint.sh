#!/bin/sh
# Start a virtual screen and a virtual sound card, then run the given command.
set -e
export DISPLAY=:99
export PULSE_SOURCE=mon.monitor

Xvfb :99 -screen 0 1280x720x24 -nolisten tcp >/dev/null 2>&1 &
pulseaudio --start --exit-idle-time=-1 >/dev/null 2>&1
pactl load-module module-null-sink sink_name=mon >/dev/null
pactl set-default-sink mon

i=0
while [ ! -e /tmp/.X11-unix/X99 ] && [ $i -lt 20 ]; do sleep 0.25; i=$((i + 1)); done

exec "$@"
