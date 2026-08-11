# KruitbosRos Dashboard

A fullscreen, touch-friendly status and expression dashboard for the KruitbosRos Yahboom ROS 2 robot. It runs locally on the Jetson using GTK 3 and WebKit2, reads ROS 2 telemetry, INA3221 power data, `tegrastats`, and Linux network information.

## Features

- Animated, pupil-free blue robot eyes with touch blinks and activity-driven expressions
- Awake, speaking, moving, bored, sleeping, low-power, thermal, and offline states
- Live arm joints, end-effector pose, base motion, and robot battery
- Jetson CPU, GPU, memory, storage, thermals, input power, and rail power
- Ethernet, Wi-Fi, IP, SSID, signal, ROS graph, and uptime information
- Two large touch targets: **Eyes** and **Robot Status**
- Fixed fullscreen layout with no scrolling

## Start

```sh
sh /home/jetson/robot-dashboard/launch-dashboard.sh
```

The launcher starts the ROS telemetry collector and local status server, then opens the native fullscreen kiosk.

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
- `server.py` — local API for system, power, network, and ROS status
- `telemetry.py` — ROS 2 telemetry collector
- `kiosk.py` — GTK/WebKit fullscreen shell
- `launch-dashboard.sh` — startup orchestration

## Publishing later

The directory is an independent Git repository. Add your online repository when ready:

```sh
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

Choose and add a license before making the repository public.
