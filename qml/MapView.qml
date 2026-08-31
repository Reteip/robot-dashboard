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
    property bool showRobotPose: navigationMode
    property bool showProjectedPaths: navigationMode
    property bool showExploreOverlay: false
    property string placementMode: "goal"
    property string navigationMessage: ""
    property var waypoints: []
    property var startMarker: ({})
    property var goalMarker: ({})
    property var robotPose: ({})
    property var localization: ({})
    property var dockStatus: ({})
    property var frontiers: []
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
    signal dockRequested()
    signal undockRequested()
    signal saveRequested(string kind, string name, string role, bool atRobot)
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
    function activePathGoal() {
        var points = root.navigationPath.points || []
        if (!points.length) return ({})
        return {x: points[points.length - 1][0], y: points[points.length - 1][1]}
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
        // In navigation the badge reports AMCL's own confidence, because that
        // is what decides whether the robot is allowed to drive at all.
        text: !map.available
            ? "○ WAITING FOR /map"
            : root.navigationMode
                ? (!root.robotPose.available ? "○ SET START"
                    : root.localization.quality === "lost" ? "▲ LOCALIZATION LOST"
                    : root.localization.quality === "weak" ? "◐ LOCALIZATION WEAK"
                    : "● LOCALIZED")
                : root.showRobotPose ? (root.robotPose.available ? "● ROBOT TRACKED" : "○ WAITING FOR POSE") : "● RECORDING"
        color: !map.available || (root.showRobotPose && !root.robotPose.available)
            ? "#f0ae36"
            : root.navigationMode && root.localization.quality === "lost" ? "#ff6978"
            : root.navigationMode && root.localization.quality === "weak" ? "#f0ae36"
            : root.accent
        font.pixelSize: 10; font.bold: true
    }
    Rectangle {
        id: imageFrame
        x: 14; y: 42; width: parent.width - 28; height: parent.height - (root.navigationMode ? 276 : 92)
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
                visible: root.showProjectedPaths && root.navigationPath.available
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
                visible: root.showProjectedPaths && root.navigationLocalPath.available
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
                visible: root.showRobotPose && root.robotPose.available
                x: displayPoint.x * mapSurface.width - width / 2
                y: displayPoint.y * mapSurface.height - height / 2
                width: 28; height: 28; radius: 14; color: "#e9f8ff"; border.color: "#24b8ff"; border.width: 3
                Text { anchors.centerIn: parent; text: "R"; color: "#07557f"; font.pixelSize: 11; font.bold: true }
                Rectangle { x: parent.width / 2; y: parent.height / 2 - 2; width: 25; height: 4; radius: 2; color: "#24b8ff"; transformOrigin: Item.Left; rotation: root.markerRotation(root.robotPose) }
            }
            Repeater {
                model: root.showExploreOverlay ? root.frontiers : []
                delegate: Rectangle {
                    property var displayPoint: root.normalizedPoint(modelData)
                    x: displayPoint.x * mapSurface.width - width / 2
                    y: displayPoint.y * mapSurface.height - height / 2
                    width: 16; height: 16; radius: 8
                    color: "#f0ae36"; border.color: "#fff1bd"; border.width: 2
                    Text { anchors.centerIn: parent; text: "F"; color: "#07131d"; font.pixelSize: 8; font.bold: true }
                }
            }
            Rectangle {
                property var goal: root.activePathGoal()
                property var displayPoint: root.normalizedPoint(goal)
                visible: root.showExploreOverlay && goal.x !== undefined
                x: displayPoint.x * mapSurface.width - width / 2
                y: displayPoint.y * mapSurface.height - height / 2
                width: 24; height: 24; radius: 5
                color: "#188fc5"; border.color: "#e4f7ff"; border.width: 2
                Text { anchors.centerIn: parent; text: "G"; color: "white"; font.pixelSize: 10; font.bold: true }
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
        Rectangle {
            visible: root.showExploreOverlay && root.map.available
            anchors.left: parent.left; anchors.leftMargin: 10
            anchors.bottom: parent.bottom; anchors.bottomMargin: 10
            width: legendRow.width + 18; height: 28; radius: 5
            color: "#d904101a"; border.color: "#31566b"
            Row {
                id: legendRow; anchors.centerIn: parent; spacing: 10
                Text { text: "F FRONTIER"; color: "#f0ae36"; font.pixelSize: 9; font.bold: true }
                Text { text: "G GOAL"; color: "#5acbff"; font.pixelSize: 9; font.bold: true }
                Text { text: "— GLOBAL"; color: "#24b8ff"; font.pixelSize: 9; font.bold: true }
                Text { text: "— LOCAL"; color: "#f0ae36"; font.pixelSize: 9; font.bold: true }
            }
        }
    }
    Rectangle {
        id: workflowPanel
        visible: root.navigationMode
        x: 14; width: parent.width - 28; height: 112
        anchors.bottom: libraryEdit.top; anchors.bottomMargin: 9
        color: "#061622"; border.color: "#1d4d68"; radius: 8
        Row {
            anchors.fill: parent; anchors.margins: 8; spacing: 8
            Rectangle {
                width: 174; height: parent.height; radius: 7
                color: root.placementMode === "initial-pose" ? "#123d32" : "#092535"
                border.color: root.placementMode === "initial-pose" ? root.accent : "#28617e"
                Column {
                    anchors.fill: parent; anchors.margins: 9; spacing: 5
                    Text { text: "1 · LOCALIZE ROBOT"; color: root.accent; font.pixelSize: 11; font.bold: true }
                    Text { width: parent.width; text: root.robotPose.available ? "Position known. Reset only if the R marker is wrong." : "Required: tap the robot's real position on the map."; color: "#8fb1c4"; font.pixelSize: 9; wrapMode: Text.WordWrap }
                    Button { width: parent.width; height: 31; text: root.robotPose.available ? "RESET START" : "SET START"
                        onClicked: root.placementModeRequested("initial-pose")
                        contentItem: Text { text: parent.text; color: "#d8f4e6"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { radius: 5; color: "#10402f"; border.color: root.accent }
                    }
                }
            }
            Rectangle {
                width: (parent.width - 190) * 0.43; height: parent.height; radius: 7
                color: root.placementMode === "goal" ? "#0d3346" : "#092535"
                border.color: root.placementMode === "goal" ? "#24b8ff" : "#28617e"
                Column {
                    anchors.fill: parent; anchors.margins: 9; spacing: 5
                    Text { text: "2A · SINGLE TARGET"; color: "#5acbff"; font.pixelSize: 11; font.bold: true }
                    Text { text: "Pick one destination, then explicitly start driving."; color: "#8fb1c4"; font.pixelSize: 9 }
                    Row { spacing: 7
                        Button { width: 130; height: 34; text: "PICK TARGET"; onClicked: root.placementModeRequested("goal")
                            contentItem: Text { text: parent.text; color: "#d8effb"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 5; color: "#0b3145"; border.color: "#24b8ff" }
                        }
                        Button { width: 145; height: 34; text: "▶ GO TO TARGET"; enabled: root.goalMarker && root.goalMarker.nx !== undefined; onClicked: root.runTargetRequested()
                            contentItem: Text { text: parent.text; color: parent.enabled ? "#d8effb" : "#607786"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 5; color: "#0b3145"; border.color: parent.enabled ? "#24b8ff" : "#405464" }
                        }
                    }
                }
            }
            Rectangle {
                width: parent.width - 190 - ((parent.width - 190) * 0.43); height: parent.height; radius: 7
                color: root.placementMode === "waypoint" ? "#3b3217" : "#092535"
                border.color: root.placementMode === "waypoint" ? "#f0ae36" : "#28617e"
                Column {
                    anchors.fill: parent; anchors.margins: 9; spacing: 5
                    Text { text: "2B · MULTI-STOP WAYPOINT ROUTE"; color: "#f0c05b"; font.pixelSize: 11; font.bold: true }
                    Text { text: "Add numbered stops, then run them in order. Queued: " + root.waypoints.length; color: "#8fb1c4"; font.pixelSize: 9 }
                    Row { spacing: 6
                        Repeater { model: [["add", "ADD STOP"], ["run", "▶ RUN ROUTE"], ["undo", "UNDO"], ["clear", "CLEAR"]]
                            delegate: Button { width: modelData[0] === "run" ? 118 : 78; height: 34; text: modelData[1]
                                enabled: modelData[0] === "add" || root.waypoints.length > 0
                                onClicked: {
                                    if (modelData[0] === "add") root.placementModeRequested("waypoint")
                                    else if (modelData[0] === "run") root.runWaypointsRequested()
                                    else if (modelData[0] === "undo") root.undoWaypointRequested()
                                    else root.clearWaypointsRequested()
                                }
                                contentItem: Text { text: parent.text; color: parent.enabled ? "#f4dfb4" : "#607786"; font.pixelSize: 9; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                background: Rectangle { radius: 5; color: "#302815"; border.color: parent.enabled ? "#c18c2e" : "#405464" }
                            }
                        }
                    }
                }
            }
        }
    }
    Row {
        id: libraryEdit
        visible: root.navigationMode
        x: 14; anchors.bottom: librarySelect.top; anchors.bottomMargin: 7; spacing: 6
        TextField {
            id: itemName; width: 210; height: 34; placeholderText: "Place or route label"
            color: "#d9effc"; font.pixelSize: 10; selectByMouse: true
            background: Rectangle { radius: 6; color: "#061a28"; border.color: "#28617e" }
        }
        Repeater { model: [["target", "SAVE PLACE"], ["route", "SAVE ROUTE"]]
            delegate: Rectangle { width: 115; height: 34; radius: 6; color: "#0a2536"; border.color: "#28617e"
                Text { anchors.centerIn: parent; text: modelData[1]; color: "#a7c7d8"; font.pixelSize: 9; font.bold: true }
                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.saveRequested(modelData[0], itemName.text, "place", false) }
            }
        }
        // Captured from the robot's own pose: park it in the dock, then press.
        Rectangle {
            width: 128; height: 34; radius: 6; color: "#10402f"
            border.color: root.robotPose.available ? root.accent : "#405464"
            opacity: root.robotPose.available ? 1 : .45
            Text { anchors.centerIn: parent; text: "⌁ DOCK IS HERE"; color: root.robotPose.available ? "#d8f4e6" : "#607786"; font.pixelSize: 9; font.bold: true }
            MouseArea {
                anchors.fill: parent; enabled: !!root.robotPose.available; cursorShape: Qt.PointingHandCursor
                onClicked: root.saveRequested("target", itemName.text || "Dock", "dock", true)
            }
        }
    }
    Row {
        id: librarySelect
        visible: root.navigationMode
        x: 14; anchors.bottom: dockStatusLine.top; anchors.bottomMargin: 7; spacing: 6
        ComboBox {
            id: savedCombo; width: 280; height: 34
            model: root.savedItems.map(function(item) {
                return (item.role === "dock" ? "DOCK · " : item.kind === "route" ? "ROUTE · " : "TARGET · ") + item.name
            })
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
        Rectangle { width: 110; height: 34; radius: 6; color: "#321921"; border.color: "#a34553"
            Text { anchors.centerIn: parent; text: "■ CANCEL"; color: "#ff8290"; font.pixelSize: 9; font.bold: true }
            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.cancelRequested() }
        }
        Repeater { model: [["dock", "⌁ GO DOCK"], ["undock", "↥ UNDOCK"]]
            delegate: Rectangle {
                id: dockAction
                width: 104; height: 34; radius: 6; color: "#10402f"
                property bool ready: !!root.dockStatus.dock_set && !!root.dockStatus.server_ready
                border.color: dockAction.ready ? root.accent : "#405464"
                opacity: dockAction.ready ? 1 : .45
                Text { anchors.centerIn: parent; text: modelData[1]; color: dockAction.ready ? "#d8f4e6" : "#607786"; font.pixelSize: 9; font.bold: true }
                MouseArea {
                    anchors.fill: parent; enabled: dockAction.ready; cursorShape: Qt.PointingHandCursor
                    onClicked: modelData[0] === "dock" ? root.dockRequested() : root.undockRequested()
                }
            }
        }
    }
    Text {
        id: dockStatusLine
        visible: root.navigationMode
        x: 14; anchors.bottom: navigationStatus.top; anchors.bottomMargin: 5; width: parent.width - 28
        text: !root.dockStatus.dock_set
            ? "No dock set for this map · park in the dock and press DOCK IS HERE"
            : "DOCK " + root.dockStatus.dock
                + (root.dockStatus.server_ready ? "" : " · start the Charging Dock service")
                + (root.dockStatus.pending ? " · RETURN QUEUED" : "")
                + (root.dockStatus.reason ? " · " + root.dockStatus.reason : "")
        color: root.dockStatus.pending ? "#f0ae36" : "#7ea2b6"
        font.pixelSize: 9; font.bold: true; elide: Text.ElideRight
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
