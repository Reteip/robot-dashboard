#!/usr/bin/env python3
"""
Publish host battery status based on Jetson VDD_IN rail voltage.

The EV60-T1219 12V→19V boost converter powers the Jetson. When the input battery
is healthy (10.8-12.6V), the VDD_IN rail stays stable at ~5.17V. As the input
battery weakens, VDD_IN drops, indicating the need to charge.

VDD_IN voltage is a reliable proxy for battery health:
- 5.2V+ = Battery healthy (10.8V+)
- 5.0-5.2V = Battery weakening  
- <5.0V = Battery low, needs charging
"""

from pathlib import Path
import rclpy
from rclpy.node import Node
from std_msgs.msg import Float32


def read_vdd_in_voltage() -> float | None:
    """Read VDD_IN rail voltage from INA3221.
    
    VDD_IN reflects the Jetson's power input health:
    - Stable at 5.17V when battery is good
    - Drops below 5.2V when battery weakens or boost converter can't maintain 19V
    """
    for device in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if (device / "name").read_text().strip() != "ina3221":
                continue
            # Read VDD_IN: the first rail that directly reflects power input quality
            for label_path in device.glob("in*_label"):
                if label_path.read_text().strip().upper() != "VDD_IN":
                    continue
                channel = label_path.stem[2:].split("_", 1)[0]
                millivolts = float((device / f"in{channel}_input").read_text())
                return millivolts / 1000.0
        except (OSError, ValueError):
            continue
    return None


class HostBatteryPublisher(Node):
    def __init__(self) -> None:
        super().__init__("host_battery_publisher")
        self.publisher = self.create_publisher(Float32, "/host_battery", 10)
        self.create_timer(1.0, self.publish_voltage)
        self.get_logger().info("Host battery publisher started (VDD_IN proxy)")

    def publish_voltage(self) -> None:
        vdd_in = read_vdd_in_voltage()
        if vdd_in is not None:
            msg = Float32()
            msg.data = vdd_in
            self.publisher.publish(msg)


def main() -> None:
    rclpy.init()
    node = HostBatteryPublisher()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()

