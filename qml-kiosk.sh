#!/bin/sh
set -eu
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/1000/gdm/Xauthority}"
export QT_SELECT="${QT_SELECT:-qt5}"
# GNOME Remote Desktop cannot reliably capture Qt's direct GL scene graph on
# this X11 session.  The software scene graph stays inside the composited
# desktop, so the local 7-inch panel and the remote VNC view show the same
# kiosk.  This dashboard intentionally keeps its QML scene lightweight.
export QT_QUICK_BACKEND="${QT_QUICK_BACKEND:-software}"
exec /usr/bin/qmlscene /home/jetson/robot-dashboard/qml/Main.qml
