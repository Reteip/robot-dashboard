#!/bin/sh
set -eu
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/1000/gdm/Xauthority}"
export QT_SELECT="${QT_SELECT:-qt5}"
# This is intentionally separate from qml-kiosk.sh: only the Eyes overlay
# uses the GPU scene graph, leaving Status and Services VNC-capturable.
unset QT_QUICK_BACKEND
# Inline shader edits must not be hidden by qmlscene's viewer cache.
export QML_DISABLE_DISK_CACHE=1
exec /usr/bin/qmlscene /home/jetson/robot-dashboard/qml/ShaderEyes.qml
