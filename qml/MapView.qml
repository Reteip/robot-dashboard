import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: root
    property var map: ({})
    property color accent: "#57db8e"
    property bool saving: false
    property bool saveSucceeded: false
    property string saveMessage: ""
    property bool navigationMode: false
    property string placementMode: "goal"
    property string navigationMessage: ""
    property var waypoints: []
    property var startMarker: ({})
    property var goalMarker: ({})
    property var robotPose: ({})
    property var navigationPath: ({})
    property var navigationLocalPath: ({})
    property var navigationState: ({})
    property var savedItems: []
    signal placementModeRequested(string mode)
    signal mapPoseSelected(real normalizedX, real normalizedY, real headingX, real headingY)
    signal undoWaypointRequested()
    signal clearWaypointsRequested()
    signal runWaypointsRequested()
    signal runTargetRequested()
    signal cancelRequested()
    signal saveRequested(string kind, string name)
    signal loadRequested(int index)
    signal deleteRequested(int index)

    function markerRotation(point) {
        return -((Number(point.yaw || 0) - Number((root.map.origin || [0, 0, 0])[2] || 0)) * 180 / Math.PI)
    }
    function normalizedPoint(point) {
        var size = root.map.size_m || [1, 1]
        var origin = root.map.origin || [0, 0, 0]
        var dx = Number(point.x || 0) - Number(origin[0] || 0)
        var dy = Number(point.y || 0) - Number(origin[1] || 0)
        var angle = Number(origin[2] || 0)
        return {
            x: (Math.cos(angle) * dx + Math.sin(angle) * dy) / Math.max(.001, Number(size[0] || 1)),
            y: 1 - (-Math.sin(angle) * dx + Math.cos(angle) * dy) / Math.max(.001, Number(size[1] || 1))
        }
    }

    radius: 11
    color: "#04101a"
    border.color: map.available ? accent : "#23465a"
    clip: true

    Text {
        x: 14; y: 12
        text: "LIVE OCCUPANCY MAP"
        color: map.available ? root.accent : "#7899ae"
        font.pixelSize: 12; font.bold: true; font.letterSpacing: 1.2
    }
    Text {
        anchors.right: parent.right; anchors.rightMargin: 14; y: 13
        text: !map.available ? "○ WAITING FOR /map" : (root.navigationMode ? (root.robotPose.available ? "● LOCALIZED" : "○ SET START") : "● RECORDING")
        color: map.available && (!root.navigationMode || root.robotPose.available) ? root.accent : "#f0ae36"
        font.pixelSize: 10; font.bold: true
    }
    Rectangle {
        id: imageFrame
        x: 14; y: 42; width: parent.width - 28; height: parent.height - (root.navigationMode ? 242 : 92)
        color: "#071925"; border.color: "#173d52"; radius: 7; clip: true
        Item {
            id: mapSurface
            anchors.centerIn: parent
            width: root.map.available ? Math.min(parent.width - 10, (parent.height - 10) * Number(root.map.image_width || 1) / Math.max(1, Number(root.map.image_height || 1))) : parent.width - 10
            height: root.map.available ? width * Number(root.map.image_height || 1) / Math.max(1, Number(root.map.image_width || 1)) : parent.height - 10
            Image {
                anchors.fill: parent
                source: root.map.available ? "http://127.0.0.1:8765/api/map.png?v=" + String(root.map.sequence || 0) + "-" + String(root.map.received || 0) : ""
                cache: false; asynchronous: true
                fillMode: Image.Stretch; smooth: false
            }
            Canvas {
                id: routeCanvas
                anchors.fill: parent
                visible: root.navigationMode && root.navigationPath.available
                onPaint: {
                    var context = getContext("2d")
                    context.clearRect(0, 0, width, height)
                    var points = root.navigationPath.points || []
                    if (points.length < 2) return
                    context.beginPath()
                    var first = root.normalizedPoint({x:points[0][0], y:points[0][1]})
                    context.moveTo(first.x * width, first.y * height)
                    for (var i = 1; i < points.length; ++i) {
                        var point = root.normalizedPoint({x:points[i][0], y:points[i][1]})
                        context.lineTo(point.x * width, point.y * height)
                    }
                    context.strokeStyle = "#24b8ff"
                    context.lineWidth = 3
                    context.stroke()
                }
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                Connections { target: root; function onNavigationPathChanged() { routeCanvas.requestPaint() } function onMapChanged() { routeCanvas.requestPaint() } }
            }
            Canvas {
                id: localRouteCanvas
                anchors.fill: parent
                visible: root.navigationMode && root.navigationLocalPath.available
                onPaint: {
                    var context = getContext("2d")
                    context.clearRect(0, 0, width, height)
                    var points = root.navigationLocalPath.points || []
                    if (points.length < 2) return
                    context.beginPath()
                    var first = root.normalizedPoint({x:points[0][0], y:points[0][1]})
                    context.moveTo(first.x * width, first.y * height)
                    for (var i = 1; i < points.length; ++i) {
                        var point = root.normalizedPoint({x:points[i][0], y:points[i][1]})
                        context.lineTo(point.x * width, point.y * height)
                    }
                    context.strokeStyle = "#f0ae36"
                    context.lineWidth = 2
                    context.stroke()
                }
                onWidthChanged: requestPaint()
                onHeightChanged: requestPaint()
                Connections { target: root; function onNavigationLocalPathChanged() { localRouteCanvas.requestPaint() } function onMapChanged() { localRouteCanvas.requestPaint() } }
            }
            Repeater {
                model: root.waypoints
                delegate: Rectangle {
                    x: Number(modelData.nx || 0) * mapSurface.width - width / 2
                    y: Number(modelData.ny || 0) * mapSurface.height - height / 2
                    width: 22; height: 22; radius: 11; color: "#f0ae36"; border.color: "#fff1bd"; border.width: 2
                    Text { anchors.centerIn: parent; text: String(index + 1); color: "#07131d"; font.pixelSize: 10; font.bold: true }
                    Rectangle { x: parent.width / 2; y: parent.height / 2 - 1; width: 19; height: 2; color: "#fff1bd"; transformOrigin: Item.Left; rotation: root.markerRotation(modelData) }
                }
            }
            Rectangle {
                property var displayPoint: root.normalizedPoint(root.robotPose)
                visible: root.navigationMode && root.robotPose.available
                x: displayPoint.x * mapSurface.width - width / 2
                y: displayPoint.y * mapSurface.height - height / 2
                width: 28; height: 28; radius: 14; color: "#e9f8ff"; border.color: "#24b8ff"; border.width: 3
                Text { anchors.centerIn: parent; text: "R"; color: "#07557f"; font.pixelSize: 11; font.bold: true }
                Rectangle { x: parent.width / 2; y: parent.height / 2 - 2; width: 25; height: 4; radius: 2; color: "#24b8ff"; transformOrigin: Item.Left; rotation: root.markerRotation(root.robotPose) }
            }
            Repeater {
                model: [root.startMarker, root.goalMarker]
                delegate: Rectangle {
                    visible: modelData && modelData.nx !== undefined
                    x: Number(modelData.nx || 0) * mapSurface.width - width / 2
                    y: Number(modelData.ny || 0) * mapSurface.height - height / 2
                    width: 24; height: 24; radius: 5; color: index === 0 ? "#2b9a65" : "#188fc5"; border.color: "#e4f7ff"; border.width: 2
                    Text { anchors.centerIn: parent; text: index === 0 ? "S" : "G"; color: "white"; font.pixelSize: 10; font.bold: true }
                    Rectangle { x: parent.width / 2; y: parent.height / 2 - 1; width: 21; height: 2; color: "white"; transformOrigin: Item.Left; rotation: root.markerRotation(modelData) }
                }
            }
            MouseArea {
                anchors.fill: parent; enabled: root.navigationMode && root.map.available
                cursorShape: enabled ? Qt.CrossCursor : Qt.ArrowCursor
                property real startX: 0
                property real startY: 0
                onPressed: function(mouse) { startX = mouse.x; startY = mouse.y }
                onReleased: function(mouse) {
                    var endX = Math.max(0, Math.min(width, mouse.x))
                    var endY = Math.max(0, Math.min(height, mouse.y))
                    root.mapPoseSelected(startX / width, startY / height, endX / width, endY / height)
                }
            }
        }
        Text {
            anchors.centerIn: parent; width: parent.width - 40
            visible: !root.map.available
            text: root.navigationMode ? "The saved navigation map is not available." : "Start one mapper and move the robot to build the map."
            color: "#718fa2"; font.pixelSize: 13; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter
        }
    }
    Row {
        id: toolRow
        visible: root.navigationMode
        x: 14; anchors.bottom: actionRow.top; anchors.bottomMargin: 7; spacing: 6
        Repeater { model: [["initial-pose", "1 · SET START"], ["goal", "2 · SEND GOAL"], ["waypoint", "3 · ADD WAYPOINT"]]
            delegate: Rectangle { width: 145; height: 34; radius: 6; color: root.placementMode === modelData[0] ? "#124233" : "#0a2536"; border.color: root.placementMode === modelData[0] ? root.accent : "#28617e"
                Text { anchors.centerIn: parent; text: modelData[1]; color: root.placementMode === modelData[0] ? root.accent : "#a7c7d8"; font.pixelSize: 9; font.bold: true }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.placementModeRequested(modelData[0]) }
            }
        }
    }
    Row {
        id: actionRow
        visible: root.navigationMode
        x: 14; anchors.bottom: libraryEdit.top; anchors.bottomMargin: 7; spacing: 6
        Repeater { model: [["target", "▶ TARGET"], ["run", "▶ RUN ROUTE"], ["undo", "↶ UNDO"], ["clear", "× CLEAR"], ["cancel", "■ CANCEL"]]
            delegate: Rectangle { width: 86; height: 34; radius: 6; color: modelData[0] === "cancel" ? "#321921" : "#0a2536"; border.color: modelData[0] === "cancel" ? "#a34553" : "#28617e"
                Text { anchors.centerIn: parent; text: modelData[1]; color: modelData[0] === "cancel" ? "#ff8290" : "#a7c7d8"; font.pixelSize: 9; font.bold: true }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: {
                    if (modelData[0] === "target") root.runTargetRequested()
                    else if (modelData[0] === "run") root.runWaypointsRequested()
                    else if (modelData[0] === "undo") root.undoWaypointRequested()
                    else if (modelData[0] === "clear") root.clearWaypointsRequested()
                    else root.cancelRequested()
                } }
            }
        }
    }
    Row {
        id: libraryEdit
        visible: root.navigationMode
        x: 14; anchors.bottom: librarySelect.top; anchors.bottomMargin: 7; spacing: 6
        TextField {
            id: itemName; width: 210; height: 34; placeholderText: "Name this target or route"
            color: "#d9effc"; font.pixelSize: 10; selectByMouse: true
            background: Rectangle { radius: 6; color: "#061a28"; border.color: "#28617e" }
        }
        Repeater { model: [["target", "SAVE TARGET"], ["route", "SAVE ROUTE"]]
            delegate: Rectangle { width: 115; height: 34; radius: 6; color: "#0a2536"; border.color: "#28617e"
                Text { anchors.centerIn: parent; text: modelData[1]; color: "#a7c7d8"; font.pixelSize: 9; font.bold: true }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.saveRequested(modelData[0], itemName.text) }
            }
        }
    }
    Row {
        id: librarySelect
        visible: root.navigationMode
        x: 14; anchors.bottom: navigationStatus.top; anchors.bottomMargin: 7; spacing: 6
        ComboBox {
            id: savedCombo; width: 280; height: 34
            model: root.savedItems.map(function(item) { return (item.kind === "route" ? "ROUTE · " : "TARGET · ") + item.name })
            displayText: count ? currentText : "No saved targets or routes"
            contentItem: Text { leftPadding: 10; text: savedCombo.displayText; color: "#a7c7d8"; font.pixelSize: 10; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
            background: Rectangle { radius: 6; color: "#061a28"; border.color: "#28617e" }
        }
        Repeater { model: [["load", "LOAD"], ["delete", "DELETE"]]
            delegate: Rectangle { width: 81; height: 34; radius: 6; color: modelData[0] === "delete" ? "#321921" : "#0a2536"; border.color: modelData[0] === "delete" ? "#a34553" : "#28617e"; opacity: savedCombo.count ? 1 : .45
                Text { anchors.centerIn: parent; text: modelData[1]; color: modelData[0] === "delete" ? "#ff8290" : "#a7c7d8"; font.pixelSize: 9; font.bold: true }
                MouseArea { anchors.fill: parent; enabled: savedCombo.count > 0; cursorShape: Qt.PointingHandCursor; onClicked: modelData[0] === "load" ? root.loadRequested(savedCombo.currentIndex) : root.deleteRequested(savedCombo.currentIndex) }
            }
        }
    }
    Text {
        id: navigationStatus
        visible: root.navigationMode
        x: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: 10; width: parent.width - 28
        text: root.navigationMessage; color: root.accent; font.pixelSize: 10; font.bold: true; elide: Text.ElideRight
    }
    Text {
        visible: !root.navigationMode
        x: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: root.saveMessage ? 28 : 15
        width: parent.width - 28
        text: root.map.available
            ? String(root.map.width || 0) + "×" + String(root.map.height || 0) + " cells  ·  " + Number(root.map.resolution_m || 0).toFixed(2) + " m/cell  ·  " + Number((root.map.size_m || [0, 0])[0]).toFixed(1) + "×" + Number((root.map.size_m || [0, 0])[1]).toFixed(1) + " m"
            : "No occupancy grid received yet"
        color: "#7ea2b6"; font.pixelSize: 10; font.bold: true; elide: Text.ElideRight
    }
    Text {
        visible: !root.navigationMode && !!root.saveMessage
        x: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: 10
        width: parent.width - 28; text: root.saveMessage
        color: root.saving ? "#f0ae36" : root.saveSucceeded ? root.accent : "#ff6978"
        font.pixelSize: 10; font.bold: true; elide: Text.ElideMiddle
    }
}
