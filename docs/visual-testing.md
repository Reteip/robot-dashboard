# CRT visual workflow

Use this note when changing the Eyes CRT screen, the CRT cabinet overlay, the eye expressions, or the bottom console buttons.

## Mental model

The Eyes view is made from four visual layers:

1. Live HTML/CSS eyes.
2. Generated CRT screen textures and eye mask assets in `assets/`.
3. Source-derived dim overlays plus the battery knob rendered as visual-only `<img>` sprites for the CRT controls.
4. `assets/crt-reference-overlay.png`, a photo-derived cabinet/glass overlay generated from the supplied source frame. The screen and battery knob center stay transparent; the rectangular buttons are baked into this overlay as pixels.

The overlay is not interactive UI. Treat it as cabinet/glass dressing only. The visible rectangular CRT buttons are part of the frame PNG; their pressed/sleep states are transparent dim patches that only replace blue/cyan glow pixels. The actual HTML buttons in the Eyes view are invisible hit areas only; do not let them paint text, rings, backgrounds, borders, shadows, or active-state transforms.

The control coordinates are expressed once in `eyes.css` as source-derived CSS variables from the 1920×1080 CRT artwork. The same coordinates place the dim overlays, the battery knob, and the transparent hit areas. Static control sprites are preloaded in `index.html` and `app.js`; JavaScript should toggle dim-overlay visibility for button states. The battery must stay as one `<img>` and rotate with CSS.

Current intended CRT button symbols:

- Eyes: `[o_o]`
- Robot Status: `[|||]`
- The left power button toggles Eyes sleep/wake. Its lamp is dim/off while sleeping.
- The right circular knob is one source sprite. Its current image orientation represents 50%; JavaScript rotates it around its center between the static 0 and 100 markers.

## Regenerate CRT assets

Regenerate assets after editing `tools/build_crt_assets.py` or replacing the source images in `assets/source-crt/`:

```sh
python3 tools/build_crt_assets.py
```

Generated files:

- `assets/crt-reference-overlay.png` — cabinet/photo overlay with screen cut out.
- `assets/crt-screen-texture.png` — curved/dark CRT glass texture over the screen aperture.
- `assets/crt-eye-mask.png` — pixelated open-eye shape mask.
- `assets/crt-dim-eyes-pressed.png` — transparent blue-only dim overlay for the Eyes button.
- `assets/crt-dim-status-pressed.png` — transparent blue-only dim overlay for the Robot Status button.
- `assets/crt-dim-power-pressed.png` and `assets/crt-dim-power-sleep.png` — transparent blue-only dim overlays for the power button.
- `assets/crt-battery-knob.png` — one knob sprite, rotated by CSS from battery percentage.
- `assets/crt-preview.png` — static reference preview for quick inspection.

Important: the cabinet overlay must have a real transparent screen aperture and battery knob aperture. The other buttons are baked into the frame image and should not have cutouts. Avoid CSS-generated visible text, CSS background-image buttons, SVG rings, or rectangular insert panes; they create blocks that do not follow the CRT perspective.

Button labels are part of the frame PNG. Preserve the supplied frame geometry, then derive dim overlays from that image:

- unpressed/awake: the frame image itself;
- pressed: transparent overlay replacing only blue/cyan pixels with dimmer blue/cyan pixels;
- power sleeping: transparent overlay replacing only the blue lamp glow with dim/off pixels.

Do not redraw the visible labels in CSS, and do not add a rectangular HTML/CSS label plate over the photo button.
Do not move the button in CSS for `:active`; toggle the dim overlay at the exact same box so the frame stays aligned.

The battery knob is also sprite-based, but it is not frame-based. JavaScript should set `--battery-angle` on `#battery-knob` using the 50% source orientation as the zero-rotation reference. It must not draw a CSS/SVG ring or swap to `battery-000.png` style frame assets. Missing battery telemetry should keep showing the last known rotation instead of resetting.

## Normal automated test pass

Run this after every code/CSS/asset change:

```sh
git diff --check
./run-tests.sh
```

The normal suite covers:

- backend parsing and telemetry math;
- frontend element IDs and DOM contracts;
- expression CSS coverage;
- overview-only CRT treatment;
- generated asset dimensions;
- no-display CRT control composition checks via `tools/verify_crt_composition.py`;
- JavaScript syntax and frontend behavior checks;
- launcher shell syntax.

To inspect the bottom-control composite without a browser/display, run:

```sh
python3 tools/verify_crt_composition.py --out /tmp/robot-dashboard-crt-controls.png
```

That helper uses the same reference coordinates, overlay cutouts, dim overlays, and knob asset as the app. It catches button cutouts that should be baked, missing screen/knob apertures, coordinate drift, and dim overlays that alter non-blue pixels.

## Real visual probe

When a desktop display or offscreen GTK/WebKit environment is available, run:

```sh
RUN_VISUAL_TESTS=1 ./run-tests.sh
```

Or directly:

```sh
python3 tests/visual_probe.py
```

The probe renders the real WebKit dashboard at 1920×1080 and checks:

- eye pair centered on the viewport;
- both eyes equal size;
- eyes remain inside the viewport;
- status view has no scrolling;
- status cards stay inside the view;
- CRT overlay/effects are hidden on Robot Status;
- expressions have nonzero visible geometry;
- open-eye states use `crt-eye-mask.png`;
- pinched states such as closed/blink/wink/flat intentionally use `mask:none`.

If it prints `visual probe: GTK display unavailable`, that is a skipped visual check, not a dashboard failure. Run it from the actual Jetson desktop session or an environment with GTK 3 and WebKit2 display support.

`./run-tests.sh` treats WebKit exit code `77` as a visual-probe skip when `RUN_VISUAL_TESTS=1` is set. Any other visual-probe failure still fails the run.

## Headless screenshots without a physical display

For a real screenshot without the kiosk display, use:

```sh
tools/headless_screenshot.sh /tmp/robot-dashboard-headless.png
```

The helper tries native Chromium/Chrome headless first. If that is unavailable, it falls back to Xvfb + the WebKit visual probe and writes a screenshot through `VISUAL_SNAPSHOT`.

If no renderer is available, it exits with code `77` and suggests the offline CRT composition verifier. That verifier is not a browser screenshot; it is a focused asset/cutout/sprite artifact check.

If neither route is available, install a native browser and Xvfb on the Jetson:

```sh
sudo apt install chromium-browser xvfb
```

Snap Chromium may not work in containers because `snap-confine` needs host capabilities and its runtime libraries. The helper skips `/snap/*` browser executables for that reason. Prefer a native `chromium`, `chromium-browser`, `google-chrome`, or `google-chrome-stable` executable for repeatable CI-style screenshots.

## Manual visual checklist

Open the dashboard at the kiosk/default size and check the Eyes view:

- The whole view reads as one old curved CRT television, not a flat web panel.
- The screen has rounded CRT glass/bulge, scanlines, pixels, glow, and subtle artifacts.
- The Robot Status screen does not get the Eyes CRT effect.
- Open eyes are visibly pixel-built.
- Blink, wink, closed, and sleep states pinch into clean thin bars.
- The bottom console does not look like a mouth under the eyes.
- The only destination from Eyes is Robot Status.
- The visible console labels are baked into the frame PNG, not recreated as CSS/HTML text.
- The power lamp is lit when eyes are awake and dim/off when eyes are sleeping.

## Cache/version reminder

When changing shipped HTML/CSS/JS behavior or generated visual assets, bump the `dashboard-*` cache version consistently in:

- `index.html`
- `server.py`
- `kiosk.py`
- `launch-dashboard.sh`
- `tests/test_frontend.py`

Then rerun the normal automated test pass.
