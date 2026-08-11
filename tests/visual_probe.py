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


def snapshot_finished(webview: WebKit2.WebView, task: object) -> None:
    global failure
    try:
        surface = webview.get_snapshot_finish(task)
        surface.write_to_png(os.environ["VISUAL_SNAPSHOT"])
    except Exception as error:
        failure = str(error)
    Gtk.main_quit()


def take_snapshot(webview: WebKit2.WebView) -> bool:
    webview.get_snapshot(
        WebKit2.SnapshotRegion.VISIBLE,
        WebKit2.SnapshotOptions.NONE,
        None,
        snapshot_finished,
    )
    return False


def snapshot_view_ready(webview: WebKit2.WebView, task: object) -> None:
    try:
        webview.run_javascript_finish(task)
    finally:
        GLib.timeout_add(350, take_snapshot, webview)


def finish_javascript(webview: WebKit2.WebView, task: object) -> None:
    global result, failure
    try:
        value = webview.run_javascript_finish(task).get_js_value().to_string()
        result = json.loads(value)
    except Exception as error:  # GLib errors vary between WebKit builds.
        failure = str(error)
    snapshot_path = os.environ.get("VISUAL_SNAPSHOT")
    if snapshot_path and not failure:
        view = os.environ.get("VISUAL_SNAPSHOT_VIEW", "overview")
        webview.run_javascript(
            f"document.querySelector('.dashboard').dataset.view={json.dumps(view)}",
            None,
            snapshot_view_ready,
        )
    else:
        Gtk.main_quit()


def loaded(webview: WebKit2.WebView, event: WebKit2.LoadEvent) -> None:
    if event != WebKit2.LoadEvent.FINISHED:
        return
    script = r"""
      (() => {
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
          const eyeStyle = getComputedStyle(eyeNodes[0]);
          expressionReport[expression] = {
            insideViewport: boxes.every(box => box.left >= -1 && box.right <= innerWidth + 1 && box.top >= -1 && box.bottom <= innerHeight + 1),
            nonzero: boxes.every(box => box.width > 1 && box.height > 1),
            eyeAnimation: eyeStyle.animationName,
            maskImage: eyeStyle.webkitMaskImage || eyeStyle.maskImage,
            slotAnimation: getComputedStyle(slots[0]).animationName,
          };
        }
        face.dataset.expression = 'neutral';
        face.dataset.mood = 'awake';
        overview.expressions = expressionReport;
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
        return JSON.stringify({overview, status, viewport:{width:innerWidth,height:innerHeight}});
      })()
    """
    webview.run_javascript(script, None, finish_javascript)


def timeout() -> bool:
    global failure
    failure = "WebKit visual probe timed out"
    Gtk.main_quit()
    return False


def main() -> int:
    available, _args = Gtk.init_check(None)
    if not available:
        print("visual probe: GTK display unavailable", file=sys.stderr)
        return 77
    window = Gtk.OffscreenWindow()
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
        "crt-eye-mask.png" in item["maskImage"]
        for expression, item in overview["expressions"].items()
        if expression not in pinched_expressions
    )
    checks.extend(
        item["maskImage"] in ("none", "")
        for expression, item in overview["expressions"].items()
        if expression in pinched_expressions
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
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
