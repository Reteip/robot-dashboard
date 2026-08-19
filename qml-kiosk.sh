#!/bin/sh
set -eu
dashboard_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/$(id -u)/gdm/Xauthority}"
export QT_SELECT="${QT_SELECT:-qt5}"
# GNOME Remote Desktop cannot reliably capture Qt's direct GL scene graph on
# this X11 session.  The software scene graph stays inside the composited
# desktop, so the local 7-inch panel and the remote VNC view show the same
# kiosk.  This dashboard intentionally keeps its QML scene lightweight.
export QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"
# Keep the user's normal X11/DPMS standby policy. The telemetry service resets
# it only while robot work is active and never changes the visible QML page.
exec /usr/bin/qmlscene "${dashboard_dir}/qml/Main.qml"
