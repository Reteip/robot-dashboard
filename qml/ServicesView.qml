import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    property var services: []
    property color cyan: "#24b8ff"
    property color mint: "#57db8e"
    property bool standardStartBusy: false
    property string standardBusyAction: ""
    property string pendingServiceId: ""
    property string pendingServiceAction: ""
    property bool standingBy: false
    property bool standbyActionBusy: false
    signal openService(var service)
    signal openMode(string title, var serviceIds)
    signal serviceAction(string serviceId, string action)
    signal startStandard()
    signal restartStandard()
    signal stopStack()
    signal openLights()
    signal rebootMinimalOnce()
    signal enterStandby()
    signal wakeFromStandby()
    signal openStandbySettings()

    readonly property var coreIds: ["controller", "base", "odometry", "robot_model", "arm"]
    readonly property var aiIds: ["mcp", "vision", "arm_intelligence", "asr", "openclaw_gateway", "openclaw_bridge"]
    readonly property var manualControlIds: ["remote_control", "keyboard_control"]
    readonly property var systemIds: ["telemetry", "dashboard_api", "kiosk", "audio"]
    readonly property var mappingIds: ["gmapping", "cartographer", "slam_toolbox", "rtabmap"]
    readonly property var navigationIds: ["nav2", "cartographer_localization"]
    readonly property var exploreIds: ["explore"]
    readonly property var mappingActionIds: ["save_map", "save_pose_graph", "save_pbstream"]
    readonly property var standardIds: coreIds.concat(aiIds).concat(["audio"])
    readonly property var iconMap: ({controller:"↔", base:"◉", odometry:"⌁", robot_model:"TF", arm:"⌁", remote_control:"⌁", keyboard_control:"⌨", mcp:"M", vision:"◎", arm_intelligence:"IK", asr:"≈", openclaw_gateway:"OC", openclaw_bridge:"↔", telemetry:"▥", dashboard_api:"API", kiosk:"▣", audio:"♪"})

    function byId(id) { for (var i = 0; i < services.length; ++i) if (services[i].id === id) return services[i]; return null }
    function rows(ids) { var values = []; for (var i = 0; i < ids.length; ++i) { var item = byId(ids[i]); if (item) values.push(item) } return values }
    function color(state) {
        if (state === "running" || state === "external") return mint
        if (state === "failed") return "#ff6978"
        if (state === "degraded") return "#f0ae36"
        if (state === "starting" || state === "stopping") return cyan
        return "#8098a8"
    }
    function healthy(ids) { var list = rows(ids), count = 0; for (var i = 0; i < list.length; ++i) if (list[i].state === "running" || list[i].state === "external") ++count; return count + "/" + list.length + " HEALTHY" }
    function worst(ids) {
        var rank = {failed:7, unavailable:6, degraded:5, starting:4, stopping:4, stopped:3, external:2, running:1, unknown:0}
        var state = "stopped", highest = -1, list = rows(ids)
        for (var i = 0; i < list.length; ++i) { var value = rank[list[i].state] || 0; if (value > highest) { highest = value; state = list[i].state } }
        return state
    }
    function modeState(ids) {
        var list = rows(ids)
        for (var i = 0; i < list.length; ++i) if (["running", "external", "starting"].includes(list[i].state)) return list[i].state
        return worst(ids)
    }
    function modeDetail(ids) { var list = rows(ids), active = []; for (var i = 0; i < list.length; ++i) if (["running", "external", "starting", "degraded", "failed"].includes(list[i].state)) active.push(list[i].name); return active.length ? active.join(" · ") : "Not active" }
    function actionFor(service) { return service && (service.state === "stopped" || service.state === "failed") ? "start" : "stop" }
    function standardActive() {
        var list = rows(standardIds)
        for (var i = 0; i < list.length; ++i)
            if (["running", "external", "starting", "degraded", "failed"].includes(list[i].state)) return true
        return false
    }
    ColumnLayout { anchors.fill: parent; spacing: 12
        ConsolePanel { Layout.fillWidth: true; Layout.preferredHeight: 112; title: "ROBOT SERVICES"; tag: root.healthy(root.coreIds); accent: root.cyan
            RowLayout { anchors.fill: parent; spacing: 13
                Rectangle { Layout.preferredWidth: 145; Layout.preferredHeight: 38; radius: 8; color: "#102433"; border.color: root.color(root.worst(root.coreIds))
                    Text { anchors.centerIn: parent; text: String(root.worst(root.coreIds)).toUpperCase(); color: root.color(root.worst(root.coreIds)); font.pixelSize: 12; font.bold: true; font.letterSpacing: 1 }
                }
                Text { Layout.fillWidth: true; text: "Touch a service for diagnostics · controls are live"; color: "#7195aa"; font.pixelSize: 12; elide: Text.ElideRight }
                Button { id: standardStartButton; Layout.preferredWidth: 205; Layout.preferredHeight: 46; enabled: !root.standardStartBusy; text: root.standardStartBusy ? String(root.standardBusyAction || "WORKING").toUpperCase() + "…" : (root.standardActive() ? "↻  RESTART STANDARD" : "▶  START STANDARD"); scale: down ? 0.96 : 1; onClicked: root.standardActive() ? root.restartStandard() : root.startStandard()
                    Behavior on scale { NumberAnimation { duration: 70 } }
                    contentItem: Row {
                        spacing: 9; anchors.centerIn: parent
                        BusyIndicator { width: 24; height: 24; running: root.standardStartBusy; visible: running; palette.highlight: root.cyan }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: standardStartButton.text; color: root.standardStartBusy ? "#e7f7ff" : root.cyan; font.pixelSize: 12; font.bold: true }
                    }
                    background: Rectangle { radius: 9; color: root.standardStartBusy || standardStartButton.down ? "#087fca" : "#09243a"; border.width: root.standardStartBusy || standardStartButton.down ? 2 : 1; border.color: root.standardStartBusy ? "#b9eaff" : root.cyan
                        SequentialAnimation on opacity { running: root.standardStartBusy; loops: Animation.Infinite; NumberAnimation { to: 0.72; duration: 420 } NumberAnimation { to: 1; duration: 420 } }
                    }
                }
                Button { Layout.preferredWidth: 175; Layout.preferredHeight: 46; text: "■  STOP STACK"; enabled: root.standardActive() && !root.standardStartBusy; onClicked: root.stopStack()
                    contentItem: Text { text: parent.text; color: "#ff8290"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 9; color: "#2a1720"; border.color: "#bc4a58" }
                }
                Button { Layout.preferredWidth: 155; Layout.preferredHeight: 46; text: "☀  LIGHTS"; onClicked: root.openLights()
                    contentItem: Text { text: parent.text; color: "#ffe7a0"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 9; color: "#2c2817"; border.color: "#b69536" }
                }
                Button { Layout.preferredWidth: 165; Layout.preferredHeight: 46; enabled: !root.standbyActionBusy; text: root.standbyActionBusy ? "WORKING…" : (root.standingBy ? "☼  WAKE UP" : "☾  STANDBY"); onClicked: root.standingBy ? root.wakeFromStandby() : root.enterStandby()
                    contentItem: Text { text: parent.text; color: root.standingBy ? "#57db8e" : "#9dc7ff"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 9; color: "#141f36"; border.color: root.standingBy ? "#3fae7a" : "#3b5f8c" }
                }
                Button { Layout.preferredWidth: 46; Layout.preferredHeight: 46; text: "⚙"; onClicked: root.openStandbySettings()
                    contentItem: Text { text: parent.text; color: "#9dc7ff"; font.pixelSize: 18; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 9; color: "#141f36"; border.color: "#3b5f8c" }
                }
                Button { Layout.preferredWidth: 240; Layout.preferredHeight: 46; text: "⭮  REBOOT MINIMAL (ONCE)"; enabled: !root.standardStartBusy; onClicked: root.rebootMinimalOnce()
                    contentItem: Text { text: parent.text; color: "#ffd7d7"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 9; color: "#2a1820"; border.color: "#d46666" }
                }
            }
        }
        RowLayout { Layout.fillWidth: true; Layout.fillHeight: true; spacing: 12
            ConsolePanel { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 620; title: "ROBOT CORE"; tag: root.healthy(root.coreIds); accent: root.cyan
                Column { anchors.fill: parent; spacing: 7
                    Repeater { model: root.rows(root.coreIds)
                        delegate: ServiceRow { width: parent.width; service: modelData; stateColor: root.color(modelData.state); icon: root.iconMap[modelData.id] || "•"; busy: root.pendingServiceId === modelData.id; busyAction: root.pendingServiceAction; onOpenRequested: root.openService(modelData); onActionRequested: root.serviceAction(modelData.id, action) }
                    }
                }
            }
            ConsolePanel { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 620; title: "AI & VOICE"; tag: root.healthy(root.aiIds); accent: "#8ac8f0"
                Column { anchors.fill: parent; spacing: 7
                    Repeater { model: root.rows(root.aiIds)
                        delegate: ServiceRow { width: parent.width; service: modelData; stateColor: root.color(modelData.state); icon: root.iconMap[modelData.id] || "•"; busy: root.pendingServiceId === modelData.id; busyAction: root.pendingServiceAction; onOpenRequested: root.openService(modelData); onActionRequested: root.serviceAction(modelData.id, action) }
                    }
                }
            }
            ColumnLayout { Layout.fillWidth: true; Layout.fillHeight: true; Layout.preferredWidth: 520; spacing: 12
                ConsolePanel { Layout.fillWidth: true; Layout.fillHeight: true; title: "OPERATING MODE"; tag: "MODES + MANUAL INPUT"; accent: "#7dbce7"
                    Column { anchors.fill: parent; spacing: 6
                        Repeater { model: [
                            ["◉", "STANDARD", ["controller", "base"], "controller", "Base robot services"],
                            ["▦", "MAPPING", root.mappingIds, "slam_toolbox", root.modeDetail(root.mappingIds)],
                            ["➤", "NAVIGATION", root.navigationIds, "nav2", root.modeDetail(root.navigationIds)],
                            ["✺", "EXPLORE", root.exploreIds, "explore", root.modeDetail(root.exploreIds)],
                            ["◇", "ROAD NETWORK", ["road_network"], "road_network", root.modeDetail(["road_network"])]
                        ]
                            delegate: Rectangle { width: parent.width; height: 54; radius: 9; color: "#091c2b"; border.color: root.color(root.modeState(modelData[2])); property var target: root.byId(modelData[3])
                                MouseArea { anchors.fill: parent; z: 0; cursorShape: Qt.PointingHandCursor; onClicked: {
                                    if (modelData[1] === "MAPPING") root.openMode("MAPPING", root.mappingIds.concat(root.mappingActionIds))
                                    else if (modelData[1] === "NAVIGATION") root.openMode("NAVIGATION", root.navigationIds)
                                    else if (modelData[1] === "EXPLORE") root.openMode("EXPLORE", root.exploreIds.concat(root.mappingActionIds))
                                    else if (target) root.openService(target)
                                } }
                                Text { x: 11; anchors.verticalCenter: parent.verticalCenter; text: modelData[0]; color: "#78c8fb"; font.pixelSize: 20; font.bold: true }
                                Column { x: 48; width: parent.width - 165; anchors.verticalCenter: parent.verticalCenter; spacing: 4
                                    Text { text: modelData[1]; color: "#d8edf8"; font.pixelSize: 14; font.bold: true; font.letterSpacing: 1 }
                                    Text { text: modelData[4]; color: "#7899ae"; font.pixelSize: 10; width: parent.width; elide: Text.ElideRight }
                                }
                                Button { z: 1; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; width: 105; height: 38; enabled: target && !(modelData[1] === "STANDARD" && root.standardStartBusy) && !["starting", "stopping", "unavailable"].includes(target.state)
                                    text: modelData[1] === "STANDARD" && root.standardStartBusy ? "WORKING…" : ((modelData[1] === "MAPPING" || modelData[1] === "NAVIGATION" || modelData[1] === "EXPLORE") ? "SELECT" : (modelData[1] === "STANDARD" && root.standardActive() ? "RESTART" : (root.modeState(modelData[2]) === "stopped" ? "START" : String(root.modeState(modelData[2])).toUpperCase())))
                                    onClicked: {
                                        if (modelData[1] === "STANDARD") root.standardActive() ? root.restartStandard() : root.startStandard()
                                        else if (modelData[1] === "MAPPING") root.openMode("MAPPING", root.mappingIds.concat(root.mappingActionIds))
                                        else if (modelData[1] === "NAVIGATION") root.openMode("NAVIGATION", root.navigationIds)
                                        else if (modelData[1] === "EXPLORE") root.openMode("EXPLORE", root.exploreIds.concat(root.mappingActionIds))
                                        else if (target) root.serviceAction(target.id, root.worst(modelData[2]) === "stopped" ? "start" : "stop")
                                    }
                                    contentItem: Text { text: parent.text; color: parent.enabled ? root.color(root.modeState(modelData[2])) : "#637b8a"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                    background: Rectangle { radius: 7; color: "#0a2334"; border.color: parent.enabled ? root.color(root.modeState(modelData[2])) : "#405464" }
                                }
                            }
                        }
                        Text { width: parent.width; height: 20; text: "MANUAL CONTROL  ·  ONE INTERFACE AT A TIME"; color: root.mint; font.pixelSize: 10; font.bold: true; font.letterSpacing: 1; verticalAlignment: Text.AlignBottom }
                        Repeater { model: root.rows(root.manualControlIds)
                            delegate: Rectangle { width: parent.width; height: 58; radius: 9; color: "#091c2b"; border.color: root.color(modelData.state)
                                MouseArea { anchors.fill: parent; z: 0; cursorShape: Qt.PointingHandCursor; onClicked: root.openService(modelData) }
                                Text { x: 12; anchors.verticalCenter: parent.verticalCenter; text: root.iconMap[modelData.id] || "•"; color: root.mint; font.pixelSize: 19; font.bold: true }
                                Column { x: 45; width: parent.width - 216; anchors.verticalCenter: parent.verticalCenter; spacing: 4
                                    Text { width: parent.width; text: modelData.name.toUpperCase(); color: "#d8edf8"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 0.5; elide: Text.ElideRight }
                                    Text { width: parent.width; text: (modelData.id === "remote_control" ? "USB GAMEPAD + ARM" : "I/J/K/L · SPACE STOPS") + "  ·  " + String(modelData.state).toUpperCase(); color: root.color(modelData.state); font.pixelSize: 9; font.bold: true; elide: Text.ElideRight }
                                }
                                Button { z: 1; anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; width: 155; height: 40; enabled: !["starting", "stopping", "unavailable"].includes(modelData.state)
                                    text: root.actionFor(modelData) === "start" ? (modelData.id === "remote_control" ? "▶  START GAMEPAD" : "▶  OPEN KEYBOARD") : "■  STOP & ZERO"
                                    onClicked: root.serviceAction(modelData.id, root.actionFor(modelData))
                                    contentItem: Text { text: parent.text; color: parent.enabled ? root.color(modelData.state === "stopped" ? "running" : modelData.state) : "#637b8a"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                    background: Rectangle { radius: 7; color: root.actionFor(modelData) === "start" ? "#0a2334" : "#2a1720"; border.color: parent.enabled ? root.color(modelData.state === "stopped" ? "running" : modelData.state) : "#405464" }
                                }
                            }
                        }
                    }
                }
                ConsolePanel { Layout.fillWidth: true; Layout.preferredHeight: 126; title: "SYSTEM"; tag: "TOUCH FOR DETAILS"; accent: "#789fc0"
                    Row { anchors.fill: parent; spacing: 6
                        Repeater { model: root.rows(root.systemIds)
                            delegate: Button { width: (parent.width - 18) / 4; height: parent.height; text: ""; onClicked: root.openService(modelData)
                                contentItem: Column { anchors.centerIn: parent; width: parent.width - 8; spacing: 5
                                    Text { text: modelData.name.replace(" Collector", "").replace(" Routing", ""); color: "#b9d9ea"; font.pixelSize: 10; font.bold: true; width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
                                    Text { text: String(modelData.state).toUpperCase(); color: root.color(modelData.state); font.pixelSize: 9; font.bold: true; width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight }
                                }
                                background: Rectangle { radius: 7; color: "#0a2131"; border.color: "#1d4c66" }
                            }
                        }
                    }
                }
            }
        }
    }
}
