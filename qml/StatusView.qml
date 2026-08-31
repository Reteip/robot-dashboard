import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    property var status: ({})
    property var history: ({})
    property color cyan: "#24b8ff"
    property color mint: "#57db8e"
    property int proofNonce: 0
    property bool showActionVisuals: false

    Timer {
        interval: 3000
        running: true
        repeat: true
        onTriggered: root.proofNonce++
    }

    function value(path, fallback) {
        var result = status
        var pieces = path.split(".")
        for (var i = 0; i < pieces.length; ++i) {
            if (result === undefined || result === null) return fallback
            result = result[pieces[i]]
        }
        return result === undefined || result === null ? fallback : result
    }
    function number(path, fallback) { return Number(value(path, fallback)) }
    function uptime(seconds) {
        seconds = Math.max(0, Math.floor(Number(seconds) || 0))
        var h = Math.floor(seconds / 3600)
        var m = Math.floor(seconds % 3600 / 60)
        var s = seconds % 60
        return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s
    }
    function joint(index) {
        var values = value("telemetry.joints.values", [])
        return values[index] && isFinite(Number(values[index].degrees)) ? Number(values[index].degrees).toFixed(1) : "—"
    }
    function pose(index, orientation) {
        var field = orientation ? "telemetry.end_effector.orientation_deg" : "telemetry.end_effector.position_m"
        var values = value(field, [])
        return values[index] !== undefined && isFinite(Number(values[index])) ? Number(values[index]).toFixed(orientation ? 1 : 3) : "—"
    }
    function eventRows() {
        var values = value("telemetry.events.values", [])
        return values.slice(Math.max(0, values.length - 4)).reverse()
    }
    function trackingActive() { return Boolean(value("telemetry.tracking.active", false)) }

    GridLayout {
        anchors.fill: parent
        columns: 5
        columnSpacing: 14
        rowSpacing: 14

        ConsolePanel {
            Layout.row: 0; Layout.column: 0; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "CORE TEMP"; tag: "LIVE"; accent: "#f0ae36"
            Column { anchors.fill: parent; spacing: 4
                HistoryChart { width: parent.width; height: parent.height * .42; samples: root.history.samples || []; field: "temperature_c"; accent: "#f0ae36"; floor: 25; ceiling: 95 }
                Row { spacing: 6
                    Text { text: root.number("system.temperature", 0).toFixed(1); color: "#e6f6ff"; font.pixelSize: 48; font.bold: true }
                    Text { text: "°C"; color: root.cyan; font.pixelSize: 17; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
                }
                Rectangle { width: parent.width; height: 3; radius: 2; color: "#1b3d52"
                    Rectangle { width: parent.width * Math.min(1, root.number("system.temperature", 0) / 90); height: parent.height; radius: 2; color: "#f0ae36" }
                }
                Text { text: "TJ " + root.number("system.temperature", 0).toFixed(1) + "° · GPU / CPU thermal array"; color: "#769ab0"; font.pixelSize: 11; width: parent.width; elide: Text.ElideRight }
            }
        }
        ConsolePanel {
            Layout.row: 0; Layout.column: 1; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "CPU LOAD"; tag: root.number("system.tegrastats.cpu_percent", root.number("system.cpu_percent", 0)).toFixed(0) + "%"; accent: root.cyan
            Column { anchors.fill: parent; spacing: 4
                HistoryChart { width: parent.width; height: parent.height * .42; samples: root.history.samples || []; field: "cpu_percent"; accent: root.cyan; floor: 0; ceiling: 100 }
                Row { spacing: 6
                    Text { text: Math.round(root.number("system.tegrastats.cpu_percent", root.number("system.cpu_percent", 0))); color: "#e6f6ff"; font.pixelSize: 48; font.bold: true }
                    Text { text: "%"; color: root.cyan; font.pixelSize: 17; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
                }
                Row { width: parent.width; spacing: 5
                    Repeater { model: 6
                        Rectangle { width: (parent.width - 25) / 6; height: 28; radius: 3; color: "#103044"; border.color: "#1a526f"
                            Rectangle { anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; height: parent.height * Math.min(.96, Math.max(.12, root.number("system.tegrastats.cpu_percent", 0) / 100 + (index % 3) * .05)); radius: 2; color: root.cyan; opacity: .82 }
                        }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: "#1a425b" }
                Grid { width: parent.width; columns: 3; spacing: 5
                    Repeater { model: [
                        ["MEM", root.number("system.memory.percent", 0).toFixed(0) + "%"],
                        ["SWAP", root.number("system.tegrastats.swap.used_mb", 0).toFixed(0) + "/" + root.number("system.tegrastats.swap.total_mb", 0).toFixed(0) + "MB"],
                        ["DISK", root.number("system.disk_percent", 0).toFixed(0) + "% · " + root.number("system.disk_free_gb", 0).toFixed(1) + "GB"]
                    ]
                        delegate: Column { width: (parent.width - 10) / 3; spacing: 2
                            Text { text: modelData[0]; color: "#668aa0"; font.pixelSize: 8; font.bold: true; font.letterSpacing: .7 }
                            Text { text: modelData[1]; color: "#cfe6f2"; font.pixelSize: 10; font.bold: true; width: parent.width; elide: Text.ElideRight }
                        }
                    }
                }
            }
        }
        ConsolePanel {
            Layout.row: 2; Layout.column: 1; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "NETWORK & WI-FI"; tag: root.value("network.online", false) ? "● ONLINE" : "○ OFFLINE"; accent: root.value("network.online", false) ? root.cyan : "#f0ae36"
            Column { anchors.fill: parent; spacing: 1
                Repeater { model: [
                    ["HOST", root.value("network.hostname", "—")], ["NETWORK", root.value("network.connection", "OFFLINE")],
                    ["INTERFACE", root.value("network.interface", "—")], ["LINK", root.value("network.speed_mbps", "—") + " Mbps"],
                    ["IP ADDRESS", root.value("network.ip", "—")], ["WI-FI", root.value("network.wifi.connected", false) ? "CONNECTED" : "OFFLINE"],
                    ["SSID", root.value("network.wifi.ssid", "—")], ["SIGNAL", root.value("network.wifi.signal_percent", "—") + "%"],
                    ["ROS GRAPH", root.value("ros.online", false) ? "ONLINE" : "STANDBY"], ["ROS NODES", root.value("ros.nodes", 0)]
                ]
                    delegate: Rectangle { width: parent.width; height: Math.max(17, (parent.height - 8) / 10); color: index % 2 ? "#081a28" : "transparent"
                        Text { anchors.left: parent.left; anchors.leftMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; color: "#63869d"; font.pixelSize: 8; font.bold: true; font.letterSpacing: .8 }
                        Text { anchors.right: parent.right; anchors.rightMargin: 4; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; color: (index === 1 || index === 5 || index === 8) ? root.cyan : "#cce2ed"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignRight; width: parent.width * .55; elide: Text.ElideLeft }
                    }
                }
            }
        }
        ConsolePanel {
            Layout.row: 1; Layout.column: 1; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "GPU LOAD"; tag: "GR3D"; accent: "#bc7aff"
            Column { anchors.fill: parent; spacing: 4
                HistoryChart { width: parent.width; height: parent.height * .42; samples: root.history.samples || []; field: "gpu_percent"; accent: "#bc7aff"; floor: 0; ceiling: 100 }
                Row { spacing: 6
                    Text { text: Math.round(root.number("system.tegrastats.gpu_percent", 0)); color: "#e6f6ff"; font.pixelSize: 48; font.bold: true }
                    Text { text: "%"; color: "#bc7aff"; font.pixelSize: 17; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
                }
                Rectangle { width: parent.width; height: 3; radius: 2; color: "#1b3d52"; Rectangle { width: parent.width * root.number("system.tegrastats.gpu_percent", 0) / 100; height: parent.height; radius: 2; color: "#bc7aff" } }
                Text { text: "Live tegrastats · graphics processor"; color: "#769ab0"; font.pixelSize: 11 }
            }
        }
        ConsolePanel {
            Layout.row: 0; Layout.column: 2; Layout.columnSpan: 3; Layout.preferredWidth: 1172; Layout.fillWidth: true; Layout.fillHeight: true
            title: "ROBOT MESSAGES"; tag: (root.value("telemetry.events.values", []).length || 0) + " RECENT"; accent: root.mint
            Column { anchors.fill: parent; spacing: 8
                Repeater { model: root.eventRows()
                    delegate: Rectangle { width: parent.width; height: 48; radius: 7; color: "#091e2c"; border.color: modelData.level === "error" || modelData.level === "fatal" ? "#74333e" : "#1d465a"
                        Rectangle { width: 3; height: parent.height; radius: 2; color: modelData.level === "warning" ? "#f0ae36" : (modelData.level === "error" || modelData.level === "fatal" ? "#ff6978" : root.mint) }
                        Text { x: 12; y: 7; width: parent.width - 20; text: String(modelData.source || "ROS").toUpperCase() + "  ·  " + new Date(Number(modelData.timestamp) * 1000).toLocaleTimeString([], {hour12:false}); color: "#85a9bd"; font.pixelSize: 10; font.bold: true; elide: Text.ElideRight }
                        Text { x: 12; y: 23; width: parent.width - 20; text: modelData.text || ""; color: "#d6eaf5"; font.pixelSize: 12; elide: Text.ElideRight }
                    }
                }
                Text { visible: root.eventRows().length === 0; text: root.value("telemetry.available", false) ? "No TTS or ROS warnings yet." : "Waiting for TTS and ROS events…"; color: "#7899ad"; font.pixelSize: 14; topPadding: 10 }
                Item { height: Math.max(0, parent.height - 4 * 56 - 86); width: 1 }
            }
        }
        ConsolePanel {
            Layout.row: 1; Layout.column: 0; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "JETSON POWER"; tag: "INA3221 · VDD_IN"; accent: "#f1cf47"
            Column { anchors.fill: parent; spacing: 3
                HistoryChart { width: parent.width; height: parent.height * .40; samples: root.history.samples || []; field: "jetson_power_w"; accent: "#f1cf47"; floor: 0 }
                Row { spacing: 6
                    Text { text: root.value("system.jetson_power.available", false) ? root.number("system.jetson_power.power_w", 0).toFixed(2) : "—"; color: "#e8f6ff"; font.pixelSize: 44; font.bold: true }
                    Text { text: "W"; color: "#f1cf47"; font.pixelSize: 16; font.bold: true; anchors.verticalCenter: parent.verticalCenter }
                }
                Grid { width: parent.width; columns: 2; spacing: 4
                    Repeater { model: [["INPUT", root.number("system.jetson_power.voltage_v", 0).toFixed(3) + " V"], ["CURRENT", root.number("system.jetson_power.current_ma", 0).toFixed(0) + " mA"], ["CPU/GPU/CV", root.number("system.jetson_power.cpu_gpu_cv_w", 0).toFixed(2) + " W"], ["SOC", root.number("system.jetson_power.soc_w", 0).toFixed(2) + " W"]]
                        delegate: Rectangle { width: (parent.width - 4) / 2; height: 24; radius: 4; color: "#0a2130"; border.color: "#1b475f"
                            Text { anchors.left: parent.left; anchors.leftMargin: 7; anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; color: "#7294a7"; font.pixelSize: 8; font.bold: true }
                            Text { anchors.right: parent.right; anchors.rightMargin: 7; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; color: "#cfe5ef"; font.pixelSize: 10; font.bold: true }
                        }
                    }
                }
            }
        }
        ConsolePanel {
            Layout.row: 2; Layout.column: 0; Layout.preferredWidth: 320; Layout.fillWidth: true; Layout.fillHeight: true
            title: "BATTERY"; tag: "DUAL 3S"; accent: root.cyan
            Column { anchors.fill: parent; spacing: 2
                HistoryChart { width: parent.width; height: parent.height * .25; samples: root.history.samples || []; field: "battery_voltage"; accent: root.cyan; floor: 8.7; ceiling: 12.7 }
                HistoryChart { width: parent.width; height: parent.height * .25; samples: root.history.samples || []; field: "host_battery_voltage"; accent: root.mint; floor: 4.9; ceiling: 5.3 }
                Row { width: parent.width; height: 32
                    Column { width: parent.width / 2; anchors.top: parent.top
                        Text { text: "ROBOT"; color: "#668aa0"; font.pixelSize: 7; font.bold: true; height: 8 }
                        Row { spacing: 0; height: 24
                            Text { text: root.value("telemetry.battery.available", false) ? Math.round(root.number("telemetry.battery.percent", 0)) : "—"; color: "#e8f6ff"; font.pixelSize: 24; font.bold: true; lineHeight: 24 }
                            Text { text: "%"; color: root.cyan; font.pixelSize: 11; anchors.bottom: parent.bottom; anchors.bottomMargin: 2 }
                        }
                    }
                    Column { width: parent.width / 2; anchors.top: parent.top; anchors.right: parent.right; anchors.rightMargin: 2
                        Text { text: root.value("telemetry.battery.available", false) ? root.number("telemetry.battery.voltage", 0).toFixed(2) + " V" : "— V"; color: "#cfeaf9"; font.pixelSize: 12; font.family: "monospace"; anchors.right: parent.right }
                    }
                }
                Row { width: parent.width; height: 32
                    Column { width: parent.width / 2; anchors.top: parent.top
                        Text { text: "HOST"; color: "#668aa0"; font.pixelSize: 7; font.bold: true; height: 8 }
                        Row { spacing: 0; height: 24
                            Text { text: root.value("telemetry.host_battery.available", false) ? Math.round(root.number("telemetry.host_battery.percent", 0)) : "—"; color: "#e8f6ff"; font.pixelSize: 24; font.bold: true; lineHeight: 24 }
                            Text { text: "%"; color: root.mint; font.pixelSize: 11; anchors.bottom: parent.bottom; anchors.bottomMargin: 2 }
                        }
                    }
                    Column { width: parent.width / 2; anchors.top: parent.top; anchors.right: parent.right; anchors.rightMargin: 2
                        Text { text: root.value("telemetry.host_battery.available", false) ? root.number("telemetry.host_battery.voltage", 0).toFixed(2) + " V" : "— V"; color: "#a0c0d0"; font.pixelSize: 12; font.family: "monospace"; anchors.right: parent.right }
                    }
                }
                Row { width: parent.width; height: 6; spacing: 2
                    Rectangle { width: parent.width / 2 - 1; height: parent.height; radius: 2; color: "#103143"; border.color: "#1b526e"; border.width: 1
                        Rectangle { width: parent.width * Math.max(0, Math.min(1, root.number("telemetry.battery.percent", 0) / 100)); height: parent.height; radius: 2; color: root.cyan }
                    }
                    Rectangle { width: parent.width / 2 - 1; height: parent.height; radius: 2; color: "#103143"; border.color: "#1b526e"; border.width: 1
                        Rectangle { width: parent.width * Math.max(0, Math.min(1, root.number("telemetry.host_battery.percent", 0) / 100)); height: parent.height; radius: 2; color: root.mint }
                    }
                }
                Row { width: parent.width; height: 8
                    Text { width: parent.width / 2; text: "ROS: M3 Pro"; color: "#769ab0"; font.pixelSize: 6; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
                    Text { width: parent.width / 2; text: "Jetson: E351S"; color: "#769ab0"; font.pixelSize: 6; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
                }
            }
        }
        ConsolePanel {
            Layout.row: 1; Layout.column: 2; Layout.columnSpan: 3; Layout.rowSpan: 2; Layout.preferredWidth: 1172; Layout.fillWidth: true; Layout.fillHeight: true
            title: root.trackingActive() ? "ROBOT VISION" : (root.showActionVisuals ? "LATEST ACTION VISUALS" : "M3 PRO DIGITAL TWIN")
            tag: root.trackingActive() ? (root.value("telemetry.tracking.fresh", false) ? "● TRACKING" : "STREAM LOST") : (root.value("telemetry.joints.available", false) ? "ARM + BASE LIVE" : "WAITING FOR ARM")
            accent: root.trackingActive() ? root.mint : root.cyan
            DigitalTwin {
                id: twin
                anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                height: parent.height * .75
                jointValues: root.value("telemetry.joints.values", [])
                endEffector: root.value("telemetry.end_effector", ({}))
                motion: root.value("telemetry.motion", ({}))
                cyan: root.cyan; mint: root.mint
                visible: !root.trackingActive() && !root.showActionVisuals
            }
            Button {
                anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8
                z: 4; width: 118; height: 28
                visible: !root.trackingActive() && !root.showActionVisuals
                text: "LATEST IMAGES"
                font.pixelSize: 9; font.bold: true
                onClicked: root.showActionVisuals = true
            }
            Column {
                anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.bottomMargin: 2
                height: parent.height * .24; spacing: 6
                visible: !root.trackingActive() && !root.showActionVisuals
                Text { text: "ARM JOINTS"; color: "#749aae"; font.pixelSize: 10; font.bold: true; font.letterSpacing: 1 }
                Grid { width: parent.width; columns: 3; spacing: 4
                    Repeater { model: ["J1", "J2", "J3", "J4", "J5", "J6"]
                        delegate: Rectangle { width: (parent.width - 8) / 3; height: 29; radius: 4; color: "#0a2232"; border.color: "#1a4b64"
                            Text { anchors.left: parent.left; anchors.leftMargin: 5; anchors.verticalCenter: parent.verticalCenter; text: modelData; color: "#6f98af"; font.pixelSize: 8; font.bold: true }
                            Text { anchors.right: parent.right; anchors.rightMargin: 5; anchors.verticalCenter: parent.verticalCenter; text: root.joint(index) + "°"; color: "#d5ebf7"; font.pixelSize: 10; font.bold: true }
                        }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: "#1b455e" }
                Text { text: "END EFFECTOR · BASE → ARM5"; color: "#749aae"; font.pixelSize: 9; font.bold: true; font.letterSpacing: .8 }
                Grid { width: parent.width; columns: 3; spacing: 4
                    Repeater { model: [["X", root.pose(0, false) + "m"], ["Y", root.pose(1, false) + "m"], ["Z", root.pose(2, false) + "m"], ["R", root.pose(0, true) + "°"], ["P", root.pose(1, true) + "°"], ["Y", root.pose(2, true) + "°"]]
                        delegate: Rectangle { width: (parent.width - 8) / 3; height: 27; radius: 4; color: "#0a2232"; border.color: "#1a4b64"
                            Text { anchors.left: parent.left; anchors.leftMargin: 5; anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; color: "#6f98af"; font.pixelSize: 8; font.bold: true }
                            Text { anchors.right: parent.right; anchors.rightMargin: 5; anchors.verticalCenter: parent.verticalCenter; text: modelData[1]; color: "#d5ebf7"; font.pixelSize: 9; font.bold: true }
                        }
                    }
                }
                Rectangle { width: parent.width; height: 1; color: "#1b455e" }
                Row { spacing: 22
                    Column { spacing: 2
                        Text { text: "LINEAR"; color: "#6f98af"; font.pixelSize: 8; font.bold: true }
                        Text { text: root.number("telemetry.motion.linear_mps", 0).toFixed(2) + " m/s"; color: root.cyan; font.pixelSize: 13; font.bold: true }
                    }
                    Column { spacing: 2
                        Text { text: "TURN"; color: "#6f98af"; font.pixelSize: 8; font.bold: true }
                        Text { text: root.number("telemetry.motion.angular_dps", 0).toFixed(1) + "°/s"; color: root.cyan; font.pixelSize: 13; font.bold: true }
                    }
                }
            }
            Item {
                anchors.fill: parent
                visible: !root.trackingActive() && root.showActionVisuals
                Column {
                    anchors.fill: parent; anchors.margins: 8; spacing: 8
                    Row {
                        width: parent.width
                        Text { text: "BEFORE → DURING → AFTER"; color: root.mint; font.pixelSize: 11; font.bold: true; font.letterSpacing: 1 }
                        Item { width: parent.width - 290; height: 1 }
                        Text { text: "CLICK TO RETURN TO TWIN"; color: "#6f95aa"; font.pixelSize: 9; font.bold: true }
                    }
                    Row {
                        width: parent.width; height: parent.height - 30; spacing: 8
                        Repeater {
                            model: [["BEFORE", "before.jpg"], ["DURING", "during.jpg"], ["AFTER", "after.jpg"]]
                            delegate: Rectangle {
                                width: (parent.width - 16) / 3; height: parent.height
                                color: "#071a27"; border.color: "#1a4b64"; radius: 5; clip: true
                                Text { z: 2; anchors.left: parent.left; anchors.leftMargin: 8; anchors.top: parent.top; anchors.topMargin: 6
                                    text: modelData[0]; color: root.mint; font.pixelSize: 9; font.bold: true }
                                Image { id: actionImage; anchors.fill: parent; anchors.margins: 3
                                    source: "http://127.0.0.1:8765/api/action-visual/" + modelData[1] + "?v=" + root.proofNonce
                                    fillMode: Image.PreserveAspectFit; asynchronous: true; cache: false }
                                Text { anchors.centerIn: parent; visible: actionImage.status !== Image.Ready
                                    text: "NO FRAME"; color: "#52758a"; font.pixelSize: 11; font.bold: true }
                            }
                        }
                    }
                }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.showActionVisuals = false }
            }
            TrackingView {
                anchors.fill: parent
                visible: root.trackingActive()
                tracking: root.value("telemetry.tracking", ({}))
            }
        }
    }
}
