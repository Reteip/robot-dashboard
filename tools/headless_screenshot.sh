#!/bin/sh
set -eu

DASHBOARD_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
OUTPUT=${1:-/tmp/robot-dashboard-headless.png}
URL=${2:-"file://${DASHBOARD_DIR}/index.html"}
SIZE=${3:-1920,1080}

run_chromium() {
  browser=$1
  profile=$(mktemp -d /tmp/robot-dashboard-chromium.XXXXXX)
  "${browser}" \
    --headless=new \
    --disable-gpu \
    --no-sandbox \
    --hide-scrollbars \
    --user-data-dir="${profile}" \
    --window-size="${SIZE}" \
    --screenshot="${OUTPUT}" \
    "${URL}"
}

is_snap_browser() {
  browser=$1
  resolved=$(readlink -f "${browser}" 2>/dev/null || echo "${browser}")
  case "${browser}" in
    /snap/*) return 0 ;;
  esac
  case "${resolved}" in
    /snap/*|/usr/bin/snap) return 0 ;;
  esac
  grep -q "/snap/bin/chromium" "${browser}" 2>/dev/null
}

for browser in chromium chromium-browser google-chrome google-chrome-stable; do
  if command -v "${browser}" >/dev/null 2>&1; then
    browser_path=$(command -v "${browser}")
    if is_snap_browser "${browser_path}"; then
      echo "Skipping ${browser_path}: Snap Chromium is not reliable in headless containers." >&2
      continue
    fi
    if run_chromium "${browser_path}"; then
      echo "${OUTPUT}"
      exit 0
    fi
  fi
done

if command -v xvfb-run >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  if VISUAL_SNAPSHOT="${OUTPUT}" RUN_VISUAL_TESTS=1 xvfb-run -a python3 "${DASHBOARD_DIR}/tests/visual_probe.py"; then
    echo "${OUTPUT}"
    exit 0
  fi
  echo "Xvfb/WebKit visual probe did not complete in this environment." >&2
fi

cat >&2 <<EOF
No working headless renderer found.

Recommended setup on the Jetson:
  sudo apt install chromium-browser xvfb

Then run:
  tools/headless_screenshot.sh /tmp/robot-dashboard-headless.png

Notes:
  - Snap Chromium may fail inside containers because snap-confine needs host capabilities.
  - Native apt Chromium/Chrome headless is preferred for screenshots.
  - Xvfb can run tests/visual_probe.py and write a screenshot without a physical display.
  - For a no-display CRT control artifact check, run:
      python3 tools/verify_crt_composition.py --out /tmp/robot-dashboard-crt-controls.png
EOF
exit 77
