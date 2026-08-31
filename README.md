# KruitbosRos Dashboard

A fullscreen native Qt Quick dashboard for the KruitbosRos Yahboom ROS 2
robot. It runs locally on the Jetson and combines robot control, mapping,
navigation, diagnostics, telemetry history, and animated robot eyes.

## Features

- Native QML touchscreen with Eyes, Robot Status, and Services views
- Keyboard and USB gamepad control with exclusive ownership and safe stopping
- Live arm, end-effector, base-motion, battery, Jetson, network, and ROS data
- SQLite-backed 30-minute charts and long-term telemetry retention
- Slam Toolbox map recording, visible occupancy-grid preview, and raster saving
- Nav2/AMCL navigation with robot pose, planned path, goals, ordered waypoints,
  progress feedback, cancellation, and a persistent target/route library
- Independent process groups, health checks, logs, conflicts, and autostart
- Zero-velocity publication before motion-critical services stop

## Install on a robot

```sh
git clone YOUR_REPOSITORY_URL ~/robot-dashboard
cd ~/robot-dashboard
./install-dashboard.sh --install-system-deps
sudo loginctl enable-linger "$USER"
./verify-installation.sh
```

The installer is idempotent. It validates the M3 Pro and micro-ROS overlays,
installs the QML runtime, user service, desktop launcher and icon, creates the
private state and map directories, removes obsolete dashboard unit/state files,
and enables the manager. It does not modify the robot ROS workspace.

Defaults are `~/M3Pro_ws`, `~/mircoROS_agent`,
`~/joy_control/start_joy_controller.py`, and `~/map/latest`. Override them with
`M3_ROBOT_WS`, `M3_ROS_ENV`, `M3_MICROROS_WS`, `M3_JOY_CONTROL`,
`M3_MAP_OUTPUT`, `M3_NAVIGATION_LIBRARY`, `M3_ASR_LIB_DIR`, or `M3_ROADNET`
before installation. Values
are persisted in `~/.config/m3pro-dashboard.env`.

Cartographer and RTAB-Map are optional. Missing optional packages appear as
unavailable without affecting Slam Toolbox or Nav2. Nav2 requires both the YAML
and PGM files at the configured map prefix.

Use `./install-dashboard.sh --no-start` to install without starting immediately.
Run `./verify-installation.sh` for a read-only installation audit.

## Start

```sh
~/robot-dashboard/launch-dashboard.sh
```

The lingering `robot-service-manager.service` owns the controller link,
telemetry collector, local API, native QML kiosk, and every robot process
started from Services. Controller, Telemetry, Dashboard API, and Kiosk start at
boot. Logs and private manager state live in
`~/.local/state/m3pro/services`.

The unit uses `NoNewPrivileges=yes` and `UMask=0077`. It needs access to ROS,
X11, NetworkManager, robot devices, and the shared `/tmp` telemetry cache.

## Mapping and navigation

1. Start Camera & LiDAR, Odometry, and Model & Static TF.
2. Open Mapping, start Slam Toolbox, drive the robot, and save the raster map.
3. Stop mapping and start Navigation. Nav2 loads the configured `latest.yaml`.
4. Select **SET START**, then tap or drag from the robot's real position. A
   drag sets its heading, matching RViz's 2D Pose Estimate behavior.
5. Select **SEND GOAL** and tap/drag a destination for single-point navigation.
   Wait for **LOCALIZED** before sending motion. The map shows the robot (`R`),
   selected target (`G`), Nav2's global path in cyan, and its live local path
   in amber. Targets and routes are rejected before localization rather than
   being passed to Nav2 in an invalid state.
6. For multi-point navigation, select **ADD WAYPOINT** and place the ordered
   stops. Use **UNDO** or **CLEAR**, then **RUN ROUTE**. Numbered markers show
   visit order and arrows show the requested heading at each stop.
7. **CANCEL** cancels single goals, waypoint routes, and through-pose actions,
   then publishes zero velocity.
8. Enter a name and use **SAVE TARGET** or **SAVE ROUTE** to keep frequently
   used destinations. Select a saved item and choose **LOAD**, then explicitly
   press **TARGET** or **RUN ROUTE** to start motion. The library defaults to
   `~/.local/state/m3pro/navigation-library.json` and survives dashboard updates.

Selecting a new target while another target or route is active first cancels
all supported Nav2 actions. This prevents a waypoint follower and direct goal
from competing for the controller. Success, cancellation, failure, remaining
distance, recovery count, and current waypoint come from the live Nav2 action
status/feedback interfaces; terminal states automatically return to ready.

Map saving creates `latest.yaml` and `latest.pgm`. Copy both files when moving a
map to another robot.

## House maps and markers

A **house map** is a named, reusable snapshot of the live map, and every marker
belongs to one. This matters because the live raster changes on every save: a
marker bound to the raster itself is orphaned the moment the house is mapped
again, whereas a marker bound to a house map survives being refined.

Manage them from the panel beside the map in Mapping, Explore and Navigation:

1. Map the house, save the raster, then enter a name and press **SAVE AS NEW**.
   The first capture adopts markers that were saved before house maps existed.
2. Add places with **SAVE PLACE** as usual. They are stored against the active
   house map in `~/.local/state/m3pro/navigation-library.json`.
3. Map more of the house later, save the raster, and press **UPDATE MAP**. The
   profile keeps its identity, so Dishwasher, Play Area and the dock all stay
   where they were.
4. **SET DEFAULT** chooses the map restored at boot. Startup only replaces the
   live map when it is already stored in a profile, so an unsaved survey is
   never overwritten.
5. **LOAD** switches houses, and **DELETE** (pressed twice) forgets a map and
   its markers. Both are refused while Slam Toolbox, Cartographer or the map
   server still holds the live map.

Profiles live in `~/map/profiles/<id>/` and hold the raster, the Slam Toolbox
pose graph, any Cartographer pbstream and the Explore metrics, so a loaded map
can be navigated *and* carried on being mapped.

## Localization confidence

Navigation runs `M3Pro_navigation house_navigation.launch.py`, which brings up
AMCL, Nav2 and a localization gate wired between the velocity smoother and the
chassis:

```text
controller/behaviours -> cmd_vel_nav -> smoother -> cmd_vel_localized
                                                 -> localization gate -> cmd_vel
```

Nothing reaches the wheels from a navigation goal without passing the gate, so
the dashboard, a saved marker and the OpenClaw navigation tool are all covered
by one check. When AMCL's pose spread exceeds 0.35 m or 0.35 rad, or its pose
goes stale, the gate publishes a stop instead of the command. Stops always pass
through, and `allow_in_place_rotation` can permit turning on the spot so AMCL
can reconverge. The map badge reads **LOCALIZED**, **LOCALIZATION WEAK** or
**LOCALIZATION LOST** from the same numbers.

## Charging dock

Docking uses the Nav2 docking server (`opennav_docking`) with an AprilTag on the
dock, started as the **Charging Dock** service alongside Navigation. Nav2 drives
to a staging pose in front of the dock under the localization gate, then the
docking server servos on the tag for the final approach — vision is at its most
reliable exactly where AMCL is least, nose-in against a fixed object.

Setting it up:

1. Print a 36h11 AprilTag and fix it to the dock, facing the robot. Tag `1`
   maps to TF frame `tag1`; the size is `apriltag.size` in
   `m3pro_bringup/config/common.yaml` (48 mm by default).
2. Park the robot in the dock, open Navigation, and press **DOCK IS HERE**. The
   dock pose is read from the robot's own map pose, which is the most accurate
   source available, and is stored as the dock marker for that house map.
3. Start **Charging Dock**. It pulls in Navigation, the camera and the AprilTag
   detector, and switches tag detection on (it is off by default to save CPU,
   and is switched back off when the service stops).
4. Measure the tag mounting offsets into
   `M3Pro_navigation/param/docking.yaml`. The tuning guide at the top of that
   file explains each one; `external_detection_translation_x` and
   `staging_x_offset` are the two that always need setting.
5. **GO DOCK** returns to the dock and **UNDOCK** backs out of it.

The battery policy returns the robot on its own. Below 25% a dock request is
queued without interrupting the current task, and it runs once the robot is
idle. Below 10% the request overrides: motion is cancelled and the robot docks —
but only if it is localized and the docking server is running. If it is lost, it
stops where it stands instead of hunting for a dock it cannot find. Thresholds
come from `M3_DOCK_REQUEST_PERCENT` and `M3_DOCK_CRITICAL_PERCENT`.

This chassis reports pack voltage only, with no current sensor and no wheel
effort feedback, so arrival is judged by pose (`use_battery_status` and
`use_stall_detection` are both off). Confirm charging from the battery trend in
the dashboard rather than from a charge report.

## RoboEyes-compatible moods

Publish `default`, `happy`, `tired`, `angry`, `laugh`, `confused`, or `blink` on
`/robot_mood`, for example:

```sh
ros2 topic pub --once /robot_mood std_msgs/msg/String "{data: happy}"
```

`F1`, `F2`, and `F3` open Eyes, Robot Status, and Services. The Eyes entry uses
a separate GPU-rendered QML window; Status and Services use the software scene
graph so they remain visible through GNOME Remote Desktop/VNC.

## Test

```sh
./run-tests.sh
```

The suite checks backend parsers, telemetry and map math, service safety,
portable installation contracts, QML structure, and launcher syntax.

## Architecture

- `qml/` — native touchscreen UI and map/navigation controls
- `assets/` — CRT frame and control sprites used by QML
- `server.py` — localhost telemetry, history, map, navigation, and control API
- `service_manager.py` — fixed service catalog, process ownership, safety, logs
- `telemetry.py` — ROS telemetry and occupancy-map collector
- `robot-service-manager.service` — boot-managed user service
- `run-service-manager.sh` — login-independent ROS environment launcher
- `install-dashboard.sh` — repeatable dependency check and installation
- `verify-installation.sh` — read-only installed-robot audit
- `launch-dashboard.sh` — desktop entry point for the manager-owned QML kiosk
- `measure-frontend.sh` — optional native kiosk CPU measurement
