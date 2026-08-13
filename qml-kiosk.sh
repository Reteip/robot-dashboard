#!/bin/sh
set -eu
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/run/user/1000/gdm/Xauthority}"
export QT_SELECT="${QT_SELECT:-qt5}"
exec /usr/bin/qmlscene /home/jetson/robot-dashboard/qml/Main.qml
