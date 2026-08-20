#!/bin/sh
set -eu
dashboard_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/$(id -u)/gdm/Xauthority}"
export QT_SELECT="${QT_SELECT:-qt5}"
# The profile twin uses only Qt Quick images and transforms, so software
# rendering remains reliable on both the panel and remote desktop sessions.
export QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"
# Keep the user's normal X11/DPMS standby policy. The telemetry service resets
# it only while robot work is active and never changes the visible QML page.
exec /usr/bin/qmlscene "${dashboard_dir}/qml/Main.qml"
