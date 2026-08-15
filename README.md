# KruitbosRos Dashboard

A fullscreen, touch-friendly status and expression dashboard for the KruitbosRos Yahboom ROS 2 robot. It runs locally on the Jetson using GTK 3 and WebKit2, reads ROS 2 telemetry, INA3221 power data, `tegrastats`, and Linux network information.

## Features

- Animated, pupil-free blue robot eyes with touch blinks and activity-driven expressions
- Awake, speaking, moving, bored, sleeping, low-power, thermal, and offline states
- Live arm joints, end-effector pose, base motion, and robot battery
- Jetson CPU, GPU, memory, storage, thermals, input power, and rail power
- Rolling 30-minute graphs backed by SQLite for battery voltage, Jetson utilization, thermals, and input power
- Five-second history retained for 30 days, then hourly averages retained for three years
- Ethernet, Wi-Fi, IP, SSID, signal, ROS graph, and uptime information
- Three large touch targets: **Eyes**, **Robot Status**, and **Services**
- Fixed fullscreen layout with no scrolling
- One-screen robot-service overview with large Start/Stop controls and a fullscreen diagnostic view

## RoboEyes-compatible moods

The face supports the four core [FluxGarage RoboEyes](https://github.com/FluxGarage/RoboEyes)
moods plus its main one-shot animations. Persistent moods remain active until
`default` is published; Angry is never selected randomly.

| ROS `/robot_mood` value | Behavior |
| --- | --- |
| `default` | Neutral rounded eyes, auto-blink, idle gaze and edge curiosity |
| `happy` | Raised, smiling lower eyelids |
| `tired` | Drooping outer eyelids |
| `angry` | Inward-sloping eyelids; explicit command only |
| `laugh` | One-shot happy vertical shake |
| `confused` | One-shot horizontal shake |
| `blink` | One-shot two-eye blink |

For example:

```sh
ros2 topic pub --once /robot_mood std_msgs/msg/String "{data: happy}"
```

## Start

```sh
sh /home/jetson/robot-dashboard/launch-dashboard.sh
```

The installed lingering user service `robot-service-manager.service` owns the
controller link, ROS telemetry collector, local status server, and fullscreen
kiosk. Controller, Telemetry, Dashboard API, and Kiosk are configured to start
at boot. Telemetry therefore records a SQLite sample every five seconds even
when the kiosk is closed. `robot-dashboard-collector.service` is retained only
as a disabled legacy fallback; do not enable both units at the same time.

## Service control

The Services screen controls a separate localhost-only process manager. The
manager continues running when the kiosk or dashboard server is closed, writes
one persistent log per process under `~/.local/state/m3pro/services`, and only
executes commands from its fixed catalog. Its private 256-bit API token is stored
with mode `0600`; the browser can only reach it through the local dashboard API.

The overview contains five core bundles, six intelligence services, mapping and
navigation modes, and four system services. Tap any row to open its full-screen
diagnostic view with dependencies, ROS nodes/topics and measured rates, process
ownership/PID/uptime, recent output, Restart, and Start on boot. Bundled rows
expose individual child controls for Camera and LiDAR, Model/TF and AprilTag,
tracking/point-cloud/waste vision, and arm kinematics/common services.

Mapping choices (GMapping, Cartographer, Slam Toolbox, and RTAB-Map) and
localization/navigation choices are mutually exclusive. Motion-critical stops
publish a zero velocity command before terminating the process group. **Stop
robot stack** requires confirmation and deliberately keeps telemetry, the API,
and the visible kiosk alive so the failure can still be diagnosed.

The user service definition is `robot-service-manager.service`. Once installed,
enable persistent startup with:

```sh
systemctl --user enable --now robot-service-manager.service
```

The unit uses `NoNewPrivileges=yes` and a private `UMask=0077`. It deliberately
does not use broad filesystem or network namespaces because it must access ROS,
the local touchscreen/X11 session, NetworkManager, serial robot devices, and
the shared `/tmp` telemetry cache.

`M3Pro_ws/startup/start-robot.sh` now starts the manager and requests the
Standard profile instead of opening many terminal-owned launch processes.

## Test

```sh
./run-tests.sh
```

The suite checks backend parsers and telemetry math, frontend DOM contracts, eye-centering invariants, expression coverage, JavaScript behavior, cache versions, and launcher syntax.

With a desktop display available, run the real WebKit geometry probe as well:

```sh
RUN_VISUAL_TESTS=1 ./run-tests.sh
```

It renders at 1920×1080 and verifies the eye pair's pixel center, equal sizing, viewport bounds, status-card bounds, and no-scroll behavior.

For CRT overlay, asset regeneration, screenshot/visual-probe expectations, and the manual Eyes-view checklist, see [docs/visual-testing.md](docs/visual-testing.md).

## Architecture

- `index.html` — dashboard structure
- `styles.css` — dashboard and status layout
- `eyes.css` — canonical eye geometry, lighting, and animation system
- `app.js` — interaction, expressions, and live UI updates
- `server.py` — local API for system, power, network, ROS status, and authenticated service-manager proxy
- `service_manager.py` — independent process groups, health checks, conflicts, autostart and logs
- `services.css` — one-screen service controls and fullscreen diagnostic layout
- `data/telemetry.sqlite3` — automatically created persistent telemetry history (ignored by Git)
- `telemetry.py` — ROS 2 telemetry collector
- `kiosk.py` — GTK/WebKit fullscreen shell
- `launch-dashboard.sh` — startup orchestration
- `run-background-collector.sh` — legacy headless collector runner
- `robot-dashboard-collector.service` — disabled legacy collector unit
- `robot-service-manager.service` — enabled independent boot/service manager unit

## Publishing later

The directory is an independent Git repository. Add your online repository when ready:

```sh
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

Choose and add a license before making the repository public.
# Dashboard frontends

The dashboard backend is shared by two kiosk frontends:

- `web` — the established GTK/WebKit touchscreen dashboard (default and recovery frontend).
- `qml` — the native Qt Quick/QML touchscreen dashboard, designed for lower visual overhead during camera, vision and arm workloads.

Both use the same telemetry collector, SQLite history, local dashboard API and robot service manager. Only one kiosk frontend runs at a time.

The QML frontend is in `qml/` and is launched by `qml-kiosk.sh`. It preserves
the three-screen touchscreen flow: a full-frame Eyes CRT display, Robot Status
with the same live system/battery/power information and SQLite-backed 30-minute
trends, and Services with start/stop actions plus a full diagnostic-output
dialog. It reuses the CRT frame, control sprites and screen texture from
`assets/`.

For responsive operation during robot work, its rich CRT effects are native Qt
Quick properties only: layered eye phosphor spill, display-wide raster lines,
phosphor pulse, and an electron-beam sweep. There are no shaders, filters, or
per-frame script loops. When CPU or memory crosses the performance threshold,
nonessential eye motion and the phosphor pulse are reduced. `measure-frontend.sh` is an optional manual
snapshot command; it is not started by the dashboard or any service.

`qml-kiosk.sh` uses Qt's software scene-graph backend by default. This avoids a
black GNOME Remote Desktop/VNC image caused by direct Qt GL rendering, while
still keeping the local 7-inch panel and remote desktop in sync.

When the QML kiosk has keyboard focus, `F1`, `F2`, and `F3` open Eyes, Robot
Status, and Services respectively. `F2` is the quick recovery shortcut for the
plain Status overview.

The Eyes entry opens a separate GPU-rendered shader window for richer bloom,
curvature, flicker and scanlines. The underlying Status/Services QML window
continues using the VNC-visible software renderer. While shader Eyes is open,
the VNC image may be black; press `F2` (or tap the physical `[|||]` control) to
close it and return to the VNC-visible Robot Status screen.

To switch from the Services API, send `{"frontend":"qml"}` or `{"frontend":"web"}` to `POST /api/frontend`. The manager stops only the visible kiosk, persists the selection in `~/.local/state/m3pro/services/frontend.json`, and starts the selected frontend. Robot services continue uninterrupted. The GNOME launcher always starts the selected frontend.

WebKit rollback is always available:

```bash
curl -X POST http://127.0.0.1:8765/api/frontend \
  -H 'Content-Type: application/json' --data '{"frontend":"web"}'
```

The Qt frontend requires the Ubuntu package `qmlscene` in addition to the installed QML modules:

```bash
sudo apt-get install qmlscene
```
