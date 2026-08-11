#!/usr/bin/env python3
"""Render the real WebKit layout and verify centering/overflow geometry."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.0")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
result: dict[str, object] | None = None
failure: str | None = None
offscreen_window: Gtk.OffscreenWindow | None = None


def take_snapshot() -> bool:
    global failure
    try:
        if offscreen_window is None:
            raise RuntimeError("offscreen window unavailable")
        surface = offscreen_window.get_surface()
        if surface is not None:
            surface.write_to_png(os.environ["VISUAL_SNAPSHOT"])
        else:
            pixbuf = offscreen_window.get_pixbuf()
            if pixbuf is None:
                raise RuntimeError("offscreen surface unavailable")
            pixbuf.savev(os.environ["VISUAL_SNAPSHOT"], "png", [], [])
    except Exception as error:
        failure = str(error)
    Gtk.main_quit()
    return False


def schedule_snapshot(webview: WebKit2.WebView) -> None:
    webview.queue_draw()
    if offscreen_window is not None:
        offscreen_window.queue_draw()
    GLib.timeout_add(1000, take_snapshot)


def finish_javascript(webview: WebKit2.WebView, task: object) -> None:
    global result, failure
    try:
        value = webview.run_javascript_finish(task).get_js_value().to_string()
        result = json.loads(value)
    except Exception as error:  # GLib errors vary between WebKit builds.
        failure = str(error)
    snapshot_path = os.environ.get("VISUAL_SNAPSHOT")
    if snapshot_path and not failure:
        schedule_snapshot(webview)
    else:
        Gtk.main_quit()


def loaded(webview: WebKit2.WebView, event: WebKit2.LoadEvent) -> None:
    if event != WebKit2.LoadEvent.FINISHED:
        return
    snapshot_view = json.dumps(os.environ.get("VISUAL_SNAPSHOT_VIEW", "overview"))
    script = r"""
      (() => {
        const snapshotView = __VISUAL_SNAPSHOT_VIEW__;
        const dashboard = document.querySelector('.dashboard');
        const face = document.getElementById('robot-face');
        dashboard.dataset.view = 'overview';
        face.dataset.mood = 'awake';
        face.dataset.expression = 'neutral';
        face.style.setProperty('--look-x', '0px');
        face.style.setProperty('--look-y', '0px');
        const slots = [...document.querySelectorAll('.eye-slot')];
        slots.forEach(slot => slot.style.transition = 'none');
        const left = slots[0].getBoundingClientRect();
        const right = slots[1].getBoundingClientRect();
        const rect = selector => {
          const node = document.querySelector(selector);
          const box = node.getBoundingClientRect();
          const style = getComputedStyle(node);
          return {left:box.left,right:box.right,width:box.width,top:box.top,height:box.height,position:style.position,display:style.display,transform:style.transform};
        };
        const pairCenter = ((left.left + left.width / 2) + (right.left + right.width / 2)) / 2;
        const overview = {
          viewportCenter: innerWidth / 2,
          pairCenter,
          centerError: Math.abs(pairCenter - innerWidth / 2),
          equalSize: Math.abs(left.width - right.width) < 0.5 && Math.abs(left.height - right.height) < 0.5,
          insideViewport: left.left >= 0 && right.right <= innerWidth,
          gap: right.left - left.right,
          geometry: {
            content:rect('.content-grid'),
            stage:rect('.robot-stage'),
            art:rect('.robot-art'),
            face:rect('.robot-face'),
            shell:rect('.face-shell'),
            eyes:rect('.eyes'),
            left:{left:left.left,right:left.right,width:left.width,top:left.top,height:left.height},
            right:{left:right.left,right:right.right,width:right.width,top:right.top,height:right.height},
          },
        };
        const expressions = [
          'neutral','wide','excited','surprised','happy','laugh','half-lidded',
          'glance-left','glance-right','curious-left','curious-right','focused',
          'focus-left','focus-right','droopy','worried','annoyed','low-power',
          'flat','closed','blink','double-blink','blink-left','blink-right',
          'wink-left','wink-right','confused'
        ];
        const moodFor = expression => expression === 'closed' ? 'sleeping' : expression === 'half-lidded' ? 'bored' : 'awake';
        const expressionReport = {};
        for (const expression of expressions) {
          face.dataset.expression = expression;
          face.dataset.mood = moodFor(expression);
          const eyeNodes = [...document.querySelectorAll('.eye')];
          const boxes = eyeNodes.map(node => node.getBoundingClientRect());
          const eyeStyles = eyeNodes.map(node => getComputedStyle(node));
          expressionReport[expression] = {
            insideViewport: boxes.every(box => box.left >= -1 && box.right <= innerWidth + 1 && box.top >= -1 && box.bottom <= innerHeight + 1),
            nonzero: boxes.every(box => box.width > 1 && box.height > 1),
            eyeAnimation: eyeStyles[0].animationName,
            eyeAnimations: eyeStyles.map(style => style.animationName),
            maskImage: eyeStyles[0].webkitMaskImage || eyeStyles[0].maskImage,
            maskImages: eyeStyles.map(style => style.webkitMaskImage || style.maskImage),
            slotAnimation: getComputedStyle(slots[0]).animationName,
          };
        }
        face.dataset.expression = 'neutral';
        face.dataset.mood = 'awake';
        overview.expressions = expressionReport;
        const transparent = value => value === 'transparent' || value === 'rgba(0, 0, 0, 0)';
        const spriteRect = selector => {
          const node = document.querySelector(selector);
          const box = node.getBoundingClientRect();
          const style = getComputedStyle(node);
          return {left:box.left,top:box.top,width:box.width,height:box.height,display:style.display,pointerEvents:style.pointerEvents,objectFit:style.objectFit};
        };
        const hitRect = selector => {
          const node = document.querySelector(selector);
          const box = node.getBoundingClientRect();
          const style = getComputedStyle(node);
          return {
            left:box.left,top:box.top,width:box.width,height:box.height,
            display:style.display,
            pointerEvents:style.pointerEvents,
            backgroundColor:style.backgroundColor,
            backgroundImage:style.backgroundImage,
            boxShadow:style.boxShadow,
            color:style.color,
            textShadow:style.textShadow,
            clipPath:style.clipPath,
            transform:style.transform,
            paintsNothing:
              transparent(style.backgroundColor) &&
              style.backgroundImage === 'none' &&
              style.boxShadow === 'none' &&
              transparent(style.color) &&
              style.textShadow === 'none' &&
              style.transform === 'none',
          };
        };
        const hiddenChildren = selector => [...document.querySelector(selector).children].every(child => getComputedStyle(child).display === 'none');
        overview.crtControls = {
          sprites: {
            power: spriteRect('#crt-power-sprite'),
            eyes: spriteRect('#crt-eyes-sprite'),
            status: spriteRect('#crt-status-sprite'),
            battery: spriteRect('#battery-knob'),
          },
          hits: {
            power: hitRect('#power-button'),
            status: hitRect('.nav-button[data-view="status"]'),
          },
          statusHitChildrenHidden: hiddenChildren('.nav-button[data-view="status"]'),
        };
        dashboard.dataset.view = 'status';
        const content = document.querySelector('.content-grid');
        const contentRect = content.getBoundingClientRect();
        const visibleCards = [...content.querySelectorAll('.card')].filter(card => getComputedStyle(card).display !== 'none');
        const status = {
          noScroll: content.scrollHeight <= content.clientHeight + 1 && document.body.scrollHeight <= innerHeight + 1,
          cardsInside: visibleCards.every(card => {
            const rect = card.getBoundingClientRect();
            return rect.top >= contentRect.top - 1 && rect.bottom <= contentRect.bottom + 1;
          }),
          visibleCards: visibleCards.length,
          crtLayerHidden: getComputedStyle(document.querySelector('.crt-glass-bulge')).display === 'none',
        };
        dashboard.dataset.view = snapshotView;
        document.querySelectorAll('.nav-button').forEach(button => {
          const active = button.dataset.view === snapshotView;
          button.classList.toggle('active', active);
          button.setAttribute('aria-pressed', String(active));
        });
        dashboard.offsetHeight;
        return JSON.stringify({overview, status, viewport:{width:innerWidth,height:innerHeight}});
      })()
    """
    script = script.replace("__VISUAL_SNAPSHOT_VIEW__", snapshot_view)
    webview.run_javascript(script, None, finish_javascript)


def timeout() -> bool:
    global failure
    failure = "WebKit visual probe timed out"
    Gtk.main_quit()
    return False


def main() -> int:
    global offscreen_window
    available, _args = Gtk.init_check(None)
    if not available:
        print("visual probe: GTK display unavailable", file=sys.stderr)
        return 77
    window = Gtk.OffscreenWindow()
    offscreen_window = window
    window.set_default_size(1920, 1080)
    webview = WebKit2.WebView()
    webview.set_size_request(1920, 1080)
    webview.connect("load-changed", loaded)
    window.add(webview)
    window.show_all()
    webview.load_uri((ROOT / "index.html").as_uri())
    GLib.timeout_add_seconds(12, timeout)
    Gtk.main()
    if failure or result is None:
        print(f"visual probe failed: {failure or 'no result'}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    overview = result["overview"]
    status = result["status"]
    checks = [
        overview["centerError"] <= 1,
        overview["equalSize"],
        overview["insideViewport"],
        overview["gap"] > 0,
        status["noScroll"],
        status["cardsInside"],
        status["visibleCards"] >= 10,
        status["crtLayerHidden"],
        all(item["insideViewport"] and item["nonzero"] for item in overview["expressions"].values()),
    ]
    pinched_expressions = {
        "flat", "closed", "blink", "double-blink", "blink-left", "blink-right",
        "wink-left", "wink-right",
    }
    checks.extend(
        all("crt-eye-mask.png" in mask_image for mask_image in item["maskImages"])
        for expression, item in overview["expressions"].items()
        if expression not in pinched_expressions
    )
    mask_expectations = {
        "flat": ("none", "none"),
        "closed": ("none", "none"),
        "blink": ("none", "none"),
        "double-blink": ("none", "none"),
        "blink-left": ("none", "crt-eye-mask.png"),
        "blink-right": ("crt-eye-mask.png", "none"),
        "wink-left": ("none", "crt-eye-mask.png"),
        "wink-right": ("crt-eye-mask.png", "none"),
    }
    for expression, expected_masks in mask_expectations.items():
        actual_masks = overview["expressions"][expression]["maskImages"]
        checks.extend(
            actual == "none" if expected == "none" else expected in actual
            for actual, expected in zip(actual_masks, expected_masks)
        )
    expected_animations = {
        "excited": "kr-eye-excited",
        "annoyed": "kr-annoyed-light",
        "low-power": "kr-voltage-sweep",
        "blink": "kr-eye-blink",
        "double-blink": "kr-eye-double-blink",
        "closed": "kr-sleep-breathe",
        "half-lidded": "kr-bored-yawn",
    }
    checks.extend(
        overview["expressions"][expression]["eyeAnimation"] == animation
        for expression, animation in expected_animations.items()
    )
    checks.extend([
        overview["expressions"]["laugh"]["slotAnimation"] == "kr-laugh",
        overview["expressions"]["confused"]["slotAnimation"] == "kr-confused",
    ])
    expected_boxes = {
        "power": (170, 915, 122, 115),
        "eyes": (386, 940, 244, 85),
        "status": (1274, 940, 271, 85),
        "battery": (1632, 912, 118, 118),
    }
    controls = overview["crtControls"]
    for name, expected in expected_boxes.items():
        sprite = controls["sprites"][name]
        left, top, width, height = expected
        checks.extend([
            abs(sprite["left"] - left) <= 1,
            abs(sprite["top"] - top) <= 1,
            abs(sprite["width"] - width) <= 1,
            abs(sprite["height"] - height) <= 1,
            sprite["display"] == "block",
            sprite["pointerEvents"] == "none",
        ])
    for name, hit in controls["hits"].items():
        checks.extend([
            hit["display"] == "block",
            hit["pointerEvents"] == "auto",
            hit["paintsNothing"],
        ])
    checks.extend([
        controls["statusHitChildrenHidden"],
        abs(controls["hits"]["power"]["left"] - expected_boxes["power"][0]) <= 1,
        abs(controls["hits"]["status"]["left"] - expected_boxes["status"][0]) <= 1,
        controls["hits"]["power"]["clipPath"] != "none",
        controls["hits"]["status"]["clipPath"] != "none",
    ])
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
