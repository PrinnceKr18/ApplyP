#!/bin/sh
# Start the virtual display and the live-view servers, then the given command.
# The VNC server listens only inside the container; the API reaches noVNC's websocket on
# port 6080 over the compose network, after checking the user may view this run.
set -e

Xvfb "$DISPLAY" -screen 0 1280x900x24 -nolisten tcp &
for i in 1 2 3 4 5 6 7 8 9 10; do
    [ -e "/tmp/.X11-unix/X${DISPLAY#:}" ] && break
    sleep 0.3
done

x11vnc -display "$DISPLAY" -localhost -forever -shared -nopw -quiet -rfbport 5900 \
    >/tmp/x11vnc.log 2>&1 &
websockify --web /usr/share/novnc 6080 localhost:5900 >/tmp/websockify.log 2>&1 &

exec "$@"
