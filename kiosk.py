#!/usr/bin/env python3
"""Native GTK/WebKit fullscreen shell for the M3 Pro dashboard."""

from __future__ import annotations

import signal
import subprocess

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.0")
from gi.repository import Gdk, Gtk, WebKit2  # noqa: E402


DASHBOARD_URL = "http://127.0.0.1:8765/?v=dashboard-1.5.7"
WINDOW_TITLE = "KruitbosRos · Robot Overview"


class DashboardWindow(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title=WINDOW_TITLE)
        self.set_default_size(1280, 800)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(False)
        self.connect("destroy", Gtk.main_quit)
        self.connect("key-press-event", self.on_key_press)

        settings = WebKit2.Settings()
        settings.set_enable_javascript(True)
        settings.set_enable_page_cache(False)
        settings.set_enable_smooth_scrolling(True)
        settings.set_enable_developer_extras(False)

        self.webview = WebKit2.WebView.new_with_settings(settings)
        self.webview.set_hexpand(True)
        self.webview.set_vexpand(True)
        self.webview.connect("load-failed", self.on_load_failed)
        self.add(self.webview)
        self.webview.load_uri(DASHBOARD_URL)

    def on_key_press(self, _window: Gtk.Window, event: Gdk.EventKey) -> bool:
        if event.keyval == Gdk.KEY_F5:
            self.webview.reload_bypass_cache()
            return True
        if event.keyval in (Gdk.KEY_F11, Gdk.KEY_Escape):
            if self.is_fullscreen():
                self.unfullscreen()
            else:
                self.fullscreen()
            return True
        return False

    def is_fullscreen(self) -> bool:
        native_window = self.get_window()
        return bool(native_window and native_window.get_state() & Gdk.WindowState.FULLSCREEN)

    def on_load_failed(
        self,
        _webview: WebKit2.WebView,
        _event: WebKit2.LoadEvent,
        _uri: str,
        _error: object,
    ) -> bool:
        # The launcher waits for the server, but retry once if desktop startup is slow.
        from gi.repository import GLib

        GLib.timeout_add_seconds(2, self.retry_load)
        return True

    def retry_load(self) -> bool:
        self.webview.load_uri(DASHBOARD_URL)
        return False


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    # This is the primary robot console, not a desktop that should blank while
    # telemetry or safety controls are in view.  The command is X11-scoped and
    # harmless when no display is available.
    try:
        subprocess.run(["xset", "s", "off", "-dpms"], timeout=2, check=False)
    except OSError:
        pass
    window = DashboardWindow()
    window.show_all()
    window.fullscreen()
    window.present()
    Gtk.main()


if __name__ == "__main__":
    main()
