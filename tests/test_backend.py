import math
import unittest
from unittest import mock

import server
import telemetry


class TelemetryMathTests(unittest.TestCase):
    def test_battery_curve_endpoints_and_interpolation(self):
        self.assertEqual(telemetry.battery_percent(9.5), 0)
        self.assertEqual(telemetry.battery_percent(12.8), 100)
        self.assertEqual(telemetry.battery_percent(11.55), 43)

    def test_quaternion_to_euler_identity(self):
        self.assertEqual(telemetry.quaternion_to_euler(0, 0, 0, 1), [0.0, 0.0, 0.0])

    def test_quaternion_to_euler_yaw(self):
        half = math.radians(45)
        self.assertEqual(telemetry.quaternion_to_euler(0, 0, math.sin(half), math.cos(half)), [0.0, 0.0, 90.0])

    def test_velocity_command_is_recorded_as_activity(self):
        class Collector:
            data = {"command": {"sequence": 4}}

            def touch(self):
                self.touched = True

        collector = Collector()
        message = telemetry.Twist()
        message.linear.x = 0.25
        message.angular.z = -0.4
        telemetry.TelemetryNode.on_command(collector, message)
        self.assertTrue(collector.touched)
        self.assertEqual(collector.data["command"]["sequence"], 5)
        self.assertTrue(collector.data["command"]["active"])
        self.assertEqual(collector.data["command"]["linear_x"], 0.25)

    def test_roboeyes_mood_command_is_recorded(self):
        class Logger:
            def warning(self, _message):
                raise AssertionError("valid mood was rejected")

        class Collector:
            data = {"mood": {"sequence": 2}}

            def touch(self):
                self.touched = True

            def get_logger(self):
                return Logger()

        collector = Collector()
        message = telemetry.String(data="tired")
        telemetry.TelemetryNode.on_mood(collector, message)
        self.assertTrue(collector.touched)
        self.assertEqual(collector.data["mood"]["name"], "tired")
        self.assertEqual(collector.data["mood"]["sequence"], 3)


class ServerParsingTests(unittest.TestCase):
    def test_parse_tegrastats_complete_sample(self):
        sample = (
            "RAM 2140/7852MB (lfb 999x4MB) SWAP 12/3926MB "
            "CPU [12%@1400,off,48%@1800,5%@1200,0%@1200,20%@1400] "
            "GR3D_FREQ 37% cpu@48.5C gpu@47.0C tj@49.0C "
            "VDD_CPU_GPU_CV 2100mW/1900mW VDD_SOC 900mW/850mW"
        )
        result = server.parse_tegrastats(sample)
        self.assertTrue(result["available"])
        self.assertEqual(result["ram"], {"used_mb": 2140, "total_mb": 7852})
        self.assertEqual(result["gpu_percent"], 37)
        self.assertEqual(len(result["cpu_cores"]), 6)
        self.assertFalse(result["cpu_cores"][1]["online"])
        self.assertEqual(result["temperatures_c"]["tj"], 49.0)
        self.assertEqual(result["power_rails"]["VDD_SOC"]["average_mw"], 850)

    @mock.patch("server.read_text")
    def test_wireless_quality_is_clamped(self, read_text):
        read_text.return_value = "Inter-| sta\n face | quality\n wlan0: 0000 70.  -42.  -256\n"
        self.assertEqual(server.wireless_quality()["wlan0"], (100, -42.0))

    def test_parse_tegrastats_empty_is_safe(self):
        result = server.parse_tegrastats("")
        self.assertFalse(result["available"])
        self.assertEqual(result["cpu_percent"], 0)
        self.assertEqual(result["cpu_cores"], [])

    @mock.patch("server.interface_ipv4", return_value="192.168.1.24")
    @mock.patch("server.default_interface", return_value="eth0")
    @mock.patch("server.wifi_ssid", return_value=None)
    @mock.patch("server.wireless_quality", return_value={})
    @mock.patch("server.read_text")
    @mock.patch("server.Path")
    def test_network_summary_wired_schema(self, path, read_text, _quality, _ssid, _default, _ipv4):
        eth = mock.Mock(name="eth0")
        eth.name = "eth0"
        net = mock.Mock()
        net.exists.return_value = True
        net.iterdir.return_value = [eth]
        def fake_path(value):
            if value == "/sys/class/net":
                return net
            item = mock.Mock()
            item.exists.return_value = False
            return item
        path.side_effect = fake_path
        read_text.side_effect = lambda value, default="": "1000" if value.endswith("/speed") else "up"
        result = server.network_summary()
        self.assertTrue(result["online"])
        self.assertEqual(result["connection"], "Ethernet")
        self.assertEqual(result["speed_mbps"], 1000)
        self.assertIn("wifi", result)

    @mock.patch.object(server.TEGRASTATS, "snapshot", return_value={"available": False})
    @mock.patch("server.robot_telemetry", return_value={"available": False})
    @mock.patch("server.ros_summary", return_value={"online": True, "nodes": 8, "domain": "30"})
    @mock.patch("server.network_summary", return_value={"online": True, "wifi": {"connected": True}})
    @mock.patch("server.ina3221_power", return_value={"available": True, "power_w": 7.2})
    @mock.patch("server.memory", return_value={"total_gb": 8.0, "used_gb": 2.0, "percent": 25})
    @mock.patch("server.cpu_temperature", return_value=47.0)
    @mock.patch("server.os.getloadavg", return_value=(1.0, 1.0, 1.0))
    @mock.patch("server.shutil.disk_usage")
    def test_status_payload_is_complete(self, disk_usage, *_mocks):
        disk_usage.return_value = mock.Mock(total=1000, used=250, free=750)
        result = server.status()
        self.assertEqual(result["robot"]["name"], "KruitbosRos")
        self.assertTrue({"temperature", "cpu_percent", "memory", "disk_percent", "uptime_seconds", "jetson_power", "tegrastats"} <= set(result["system"]))
        self.assertTrue({"network", "ros", "telemetry", "timestamp"} <= set(result))


if __name__ == "__main__":
    unittest.main()
