import re
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DashboardParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.eye_sides = []
        self.nav_views = []

    def handle_starttag(self, _tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"])
        if values.get("data-eye"):
            self.eye_sides.append(values["data-eye"])
        if values.get("data-view") and "nav-button" in values.get("class", ""):
            self.nav_views.append(values["data-view"])


class FrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "index.html").read_text(encoding="utf-8")
        cls.css = (ROOT / "eyes.css").read_text(encoding="utf-8")
        cls.app = (ROOT / "app.js").read_text(encoding="utf-8")
        cls.parser = DashboardParser()
        cls.parser.feed(cls.html)

    def test_html_ids_are_unique(self):
        self.assertEqual(len(self.parser.ids), len(set(self.parser.ids)))

    def test_all_literal_javascript_ids_exist(self):
        referenced = set(re.findall(r"\$\(['\"]([^'\"]+)['\"]\)", self.app))
        missing = sorted(referenced - set(self.parser.ids))
        self.assertEqual(missing, [], f"JavaScript references missing elements: {missing}")

    def test_two_touch_views_and_two_eye_targets(self):
        self.assertEqual(self.parser.nav_views, ["overview", "status"])
        self.assertEqual(self.parser.eye_sides, ["left", "right"])

    def test_eye_pair_has_single_centering_authority(self):
        legacy = (ROOT / "styles.css").read_text(encoding="utf-8")
        combined = legacy + "\n" + self.css
        self.assertIn("justify-content:center", self.css)
        self.assertIn("gap:var(--eye-gap)", self.css)
        self.assertIn("flex:0 0 var(--eye-size)", self.css)
        self.assertNotRegex(combined, r"eye-slot:(?:first|last)-child")
        self.assertNotRegex(combined, r"eye-slot[^}]*\bleft:\s*\d")

    def test_gaze_is_on_slot_and_shape_is_on_eye(self):
        slot = re.search(r"\.dashboard\[data-view=\"overview\"\] \.eye-slot \{(.*?)\n\}", self.css, re.S)
        eye = re.search(r"\.dashboard\[data-view=\"overview\"\] \.robot-face\[data-expression\] \.eye \{(.*?)\n\}", self.css, re.S)
        self.assertIsNotNone(slot)
        self.assertIsNotNone(eye)
        self.assertIn("translate(var(--look-x),var(--look-y))", slot.group(1))
        self.assertIn("left:0", eye.group(1))
        self.assertIn("top:0", eye.group(1))

    def test_every_runtime_expression_has_css(self):
        expressions = set(re.findall(r"showExpression\([^,]+,\s*['\"]([^'\"]+)", self.app))
        expressions.update(re.findall(r"\['([^']+)',\s*\d+\]", self.app))
        required = {"neutral", "blink-left", "blink-right"} | expressions
        missing = sorted(value for value in required if f'data-expression="{value}"' not in self.css)
        self.assertEqual(missing, [], f"Expressions without styling: {missing}")

    def test_glass_glow_and_reduced_motion_are_defined(self):
        self.assertIn("Ambient light is independent", self.css)
        self.assertIn("Glass highlight", self.css)
        self.assertIn("prefers-reduced-motion:reduce", self.css)
        self.assertIn("kr-voltage-sweep", self.css)
        self.assertIn("kr-eye-blink", self.css)

    def test_cache_version_is_consistent(self):
        version = "dashboard-1.0.0"
        files = ["index.html", "server.py", "kiosk.py", "launch-dashboard.sh"]
        for name in files:
            self.assertIn(version, (ROOT / name).read_text(encoding="utf-8"), name)

    def test_status_is_fixed_and_complete(self):
        status_ids = {
            "temperature", "cpu", "gpu", "memory", "disk", "jetson-power",
            "network-state", "network-interface", "network-link", "ip", "wifi-state",
            "wifi-ssid", "wifi-signal", "ros-state", "ros-nodes", "uptime",
            "joint-1", "joint-6", "pose-x", "pose-yaw", "linear-speed",
            "angular-speed", "battery-percent", "battery-voltage",
        }
        self.assertFalse(status_ids - set(self.parser.ids))
        styles = (ROOT / "styles.css").read_text(encoding="utf-8")
        self.assertIn('.dashboard[data-view="status"] .content-grid', styles)
        self.assertRegex(styles, r'data-view="status"[^}]*overflow:hidden')


if __name__ == "__main__":
    unittest.main()
