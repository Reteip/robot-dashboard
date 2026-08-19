import QtQuick 2.15

Item {
    id: root
    property var tracking: ({})
    property int refreshToken: 0

    Timer {
        interval: 200
        running: root.visible && Boolean(root.tracking.active)
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refreshToken += 1
    }

    Rectangle { anchors.fill: parent; color: "#02080d"; radius: 8 }
    Image {
        anchors.fill: parent
        anchors.margins: 4
        source: Boolean(root.tracking.active) && Boolean(root.tracking.fresh)
            ? "http://127.0.0.1:8765/api/tracking.jpg?v=" + root.refreshToken : ""
        cache: false
        asynchronous: true
        fillMode: Image.PreserveAspectFit
        smooth: true
    }
    Rectangle {
        anchors.fill: parent
        color: "#02080d"
        opacity: .88
        visible: !Boolean(root.tracking.fresh)
        Text {
            anchors.centerIn: parent
            text: "TRACKER UNAVAILABLE"
            color: "#ff6978"
            font.pixelSize: 24
            font.bold: true
            font.letterSpacing: 1.5
        }
    }
    Rectangle {
        anchors.left: parent.left; anchors.top: parent.top
        anchors.margins: 12
        width: 90; height: 28; radius: 5
        color: "#092a22"; border.color: "#57db8e"
        Text { anchors.centerIn: parent; text: "● LIVE"; color: "#57db8e"; font.pixelSize: 11; font.bold: true }
    }
}
