#!/usr/bin/env bash
# Idempotent per-user installation for an M3 Pro robot dashboard.
set -euo pipefail

dashboard_source="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
dashboard_home="${HOME}/robot-dashboard"
robot_ws="${M3_ROBOT_WS:-${HOME}/M3Pro_ws}"
ros_env="${M3_ROS_ENV:-${robot_ws}/startup/ros-env.sh}"
microros_ws="${M3_MICROROS_WS:-${HOME}/mircoROS_agent}"
joy_control="${M3_JOY_CONTROL:-${HOME}/joy_control/start_joy_controller.py}"
map_output="${M3_MAP_OUTPUT:-${HOME}/map/latest}"
navigation_library="${M3_NAVIGATION_LIBRARY:-${HOME}/.local/state/m3pro/navigation-library.json}"
asr_lib_dir="${M3_ASR_LIB_DIR:-${HOME}/software/vioce_toolbox_lib}"
roadnet="${M3_ROADNET:-${robot_ws}/RoadNetwork/cli/roadnet}"
start_service=true
install_system_deps=false

for argument in "$@"; do
    case "${argument}" in
        --no-start) start_service=false ;;
        --install-system-deps) install_system_deps=true ;;
        -h|--help)
            echo "Usage: $0 [--install-system-deps] [--no-start]"
            exit 0
            ;;
        *) echo "Unknown option: ${argument}" >&2; exit 64 ;;
    esac
done

apt_packages=(
    curl python3 qmlscene qml-module-qtqml qml-module-qtquick2 qml-module-qtquick-controls2
    qml-module-qtquick-layouts qml-module-qtquick-window2 gnome-terminal
    # Nav2 docking server and its plugin interface, used for AprilTag docking.
    ros-humble-opennav-docking ros-humble-opennav-docking-msgs ros-humble-opennav-docking-core
)
missing_apt=()
for package in "${apt_packages[@]}"; do
    dpkg-query -W -f='${Status}' "${package}" 2>/dev/null | grep -q 'install ok installed' || missing_apt+=("${package}")
done
if ((${#missing_apt[@]})); then
    if [[ "${install_system_deps}" == true ]]; then
        sudo apt-get update
        sudo apt-get install -y "${missing_apt[@]}"
    else
        echo "Missing Ubuntu packages: ${missing_apt[*]}" >&2
        echo "Rerun with --install-system-deps, or install them and rerun." >&2
        exit 1
    fi
fi

if [[ ! -r "${ros_env}" ]]; then
    echo "Missing ROS environment: ${ros_env}" >&2
    echo "Set M3_ROBOT_WS or M3_ROS_ENV for this robot, then rerun." >&2
    exit 1
fi
if [[ ! -r "${microros_ws}/install/setup.bash" ]]; then
    echo "Missing micro-ROS overlay: ${microros_ws}/install/setup.bash" >&2
    exit 1
fi
if [[ ! -r "${joy_control}" ]]; then
    echo "Missing remote-controller launcher: ${joy_control}" >&2
    exit 1
fi

set +u
source "${ros_env}"
set -u
required_ros=(m3pro_bringup M3Pro_navigation nav2_map_server nav2_msgs slam_mapping yahboomcar_ctrl)
missing_ros=()
for package in "${required_ros[@]}"; do
    ros2 pkg prefix "${package}" >/dev/null 2>&1 || missing_ros+=("${package}")
done
if ((${#missing_ros[@]})); then
    echo "Missing required ROS packages in ${ros_env}: ${missing_ros[*]}" >&2
    echo "Build/source the M3 Pro workspace, then rerun this installer." >&2
    exit 1
fi

if [[ "${dashboard_source}" != "${dashboard_home}" ]]; then
    if [[ -e "${dashboard_home}" || -L "${dashboard_home}" ]]; then
        echo "${dashboard_home} already exists and is not this checkout." >&2
        echo "Move this checkout there or remove the conflicting path yourself." >&2
        exit 1
    fi
    ln -s "${dashboard_source}" "${dashboard_home}"
fi

chmod +x "${dashboard_source}"/*.sh
mkdir -p \
    "${HOME}/.config/systemd/user" \
    "${HOME}/.local/share/applications" \
    "${HOME}/.local/share/icons/hicolor/256x256/apps" \
    "${HOME}/.local/state/m3pro/services" \
    "$(dirname -- "${navigation_library}")" \
    "$(dirname -- "${map_output}")"
environment_file="${HOME}/.config/m3pro-dashboard.env"
if [[ ! -e "${environment_file}" ]]; then
    {
        printf 'M3_ROBOT_WS=%s\n' "${robot_ws}"
        printf 'M3_ROS_ENV=%s\n' "${ros_env}"
        printf 'M3_MICROROS_WS=%s\n' "${microros_ws}"
        printf 'M3_JOY_CONTROL=%s\n' "${joy_control}"
        printf 'M3_MAP_OUTPUT=%s\n' "${map_output}"
        printf 'M3_NAVIGATION_LIBRARY=%s\n' "${navigation_library}"
        printf 'M3_ASR_LIB_DIR=%s\n' "${asr_lib_dir}"
        printf 'M3_ROADNET=%s\n' "${roadnet}"
    } >"${environment_file}"
    chmod 0600 "${environment_file}"
fi
install -m 0644 "${dashboard_source}/robot-service-manager.service" "${HOME}/.config/systemd/user/robot-service-manager.service"
install -m 0644 "${dashboard_source}/kruitbosros-dashboard.desktop" "${HOME}/.local/share/applications/kruitbosros-dashboard.desktop"
install -m 0644 "${dashboard_source}/assets/kruitbosros-dashboard-icon.png" "${HOME}/.local/share/icons/hicolor/256x256/apps/kruitbosros-dashboard.png"

systemctl --user disable --now robot-dashboard-collector.service >/dev/null 2>&1 || true
rm -f "${HOME}/.config/systemd/user/robot-dashboard-collector.service"
rm -f "${HOME}/.local/state/m3pro/services/frontend.json"
systemctl --user daemon-reload
if [[ "${start_service}" == true ]]; then
    systemctl --user enable --now robot-service-manager.service
else
    systemctl --user enable robot-service-manager.service
fi

optional_ros=(cartographer_ros rtabmap_launch)
missing_optional=()
for package in "${optional_ros[@]}"; do
    ros2 pkg prefix "${package}" >/dev/null 2>&1 || missing_optional+=("${package}")
done

echo "Dashboard installed from ${dashboard_source}"
echo "Saved maps: ${map_output}.{yaml,pgm}"
echo "Saved navigation targets/routes: ${navigation_library}"
if ((${#missing_optional[@]})); then
    echo "Optional backends unavailable until installed: ${missing_optional[*]}"
fi
if ! loginctl show-user "${USER}" -p Linger --value 2>/dev/null | grep -qx yes; then
    echo "Boot without login requires: sudo loginctl enable-linger ${USER}"
fi
echo "Verify with: ${dashboard_home}/verify-installation.sh"
