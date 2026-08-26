import QtQuick 2.15
import QtQuick.Controls 2.15

Rectangle {
    id: row
    property var service: ({})
    property color stateColor: "#8098a8"
    property string icon: "•"
    property bool busy: false
    property string busyAction: ""
    signal openRequested()
    signal actionRequested(string action)

    height: 64
    radius: 10
    color: "#091c2b"
    border.width: 1
    border.color: stateColor === "#8098a8" ? "#1b4058" : Qt.rgba(stateColor.r, stateColor.g, stateColor.b, .56)
    function startable() { return service.state === "stopped" || service.state === "failed" }
    function actionLabel() {
        if (busy) return busyAction === "start" ? "STARTING…" : busyAction === "stop" ? "STOPPING…" : "WORKING…"
        if (service.state === "unavailable") return "UNAVAILABLE"
        if (service.group === "mapping_action" && service.state === "stopped") return "▶ RUN"
        if (service.state === "starting") return "STARTING…"
        if (service.state === "stopping") return "STOPPING…"
        return startable() ? "▶ START" : "■ STOP"
    }
    MouseArea { anchors.fill: parent; z: 0; cursorShape: Qt.PointingHandCursor; onClicked: row.openRequested() }
    Rectangle { x: 9; anchors.verticalCenter: parent.verticalCenter; width: 46; height: 46; radius: 8; color: "#0a2536"; border.color: "#20516d"
        Text { anchors.centerIn: parent; text: row.icon; color: "#81ceff"; font.pixelSize: row.icon.length > 2 ? 13 : 20; font.bold: true }
    }
    Column { x: 68; width: parent.width - 214; anchors.verticalCenter: parent.verticalCenter; spacing: 4
        Text { text: row.service.name || "SERVICE"; color: "#d8edf8"; font.pixelSize: 15; font.bold: true; width: parent.width; elide: Text.ElideRight }
        Row { spacing: 7; width: parent.width
            Rectangle { width: 7; height: 7; radius: 4; color: row.stateColor; anchors.verticalCenter: parent.verticalCenter }
            Text { text: String(row.service.state || "unknown").toUpperCase() + "  ·  " + (row.service.diagnosis || ""); color: row.stateColor; font.pixelSize: 10; font.bold: true; width: parent.width - 14; elide: Text.ElideRight }
        }
    }
    Button { z: 1; anchors.right: parent.right; anchors.rightMargin: 9; anchors.verticalCenter: parent.verticalCenter; width: 118; height: 45
        enabled: !row.busy && !["starting", "stopping", "unavailable"].includes(row.service.state)
        text: row.actionLabel()
        scale: down ? 0.95 : 1.0
        Behavior on scale { NumberAnimation { duration: 70 } }
        onClicked: row.actionRequested(row.startable() ? "start" : "stop")
        contentItem: Text { text: parent.text; color: parent.enabled ? row.stateColor : "#607786"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
        background: Rectangle { radius: 8; color: row.busy || parent.down ? "#087fca" : (row.startable() ? "#0a2235" : "#0b2826"); border.width: row.busy ? 2 : 1; border.color: row.busy ? "#b9eaff" : (parent.enabled ? row.stateColor : "#405464")
            SequentialAnimation on opacity { running: row.busy; loops: Animation.Infinite; NumberAnimation { to: 0.72; duration: 420 } NumberAnimation { to: 1; duration: 420 } }
        }
    }
}
