#!/usr/bin/env bash
# Launch one of the robot's supplied interactive control programs in a real
# terminal window.  Keyboard teleoperation reads stdin, so running it as a
# background service without this terminal would look started but be unusable.
set -euo pipefail

mode="${1:-}"
robot_ws="${M3_ROBOT_WS:-${HOME}/M3Pro_ws}"
joy_control="${M3_JOY_CONTROL:-${HOME}/joy_control/start_joy_controller.py}"
export DISPLAY="${DISPLAY:-:0}"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
if [[ -z "${XAUTHORITY:-}" ]]; then
    if [[ -r "${XDG_RUNTIME_DIR}/gdm/Xauthority" ]]; then
        export XAUTHORITY="${XDG_RUNTIME_DIR}/gdm/Xauthority"
    else
        export XAUTHORITY="${HOME}/.Xauthority"
    fi
fi

case "$mode" in
    remote)
        # The gamepad controller already owns a small native status window;
        # launching it directly avoids an empty terminal sitting behind it.
        source "${robot_ws}/startup/ros-env.sh"
        exec /usr/bin/python3 "${joy_control}"
        ;;
    keyboard)
        exec /usr/bin/gnome-terminal --wait --title="M3 Pro Keyboard Control" -- bash -lc '
            source "${M3_ROBOT_WS:-${HOME}/M3Pro_ws}/startup/ros-env.sh"
            exec ros2 run yahboomcar_ctrl yahboom_keyboard
        '
        ;;
    *)
        echo "Usage: $0 {remote|keyboard}" >&2
        exit 64
        ;;
esac
