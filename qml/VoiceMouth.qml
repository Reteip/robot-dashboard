import QtQuick 2.15

Item {
    id: mouth
    property string voiceState: "idle"
    property string activity: "idle"
    property color mouthColor: "#72caff"
    property bool pinched: false
    property real phase: 0
    property int barCount: 9
    property bool actionActive: ["idle", "ready", ""].indexOf(activity) < 0

    function barLevel(index) {
        var center = (barCount - 1) / 2
        var centerWeight = 1 - Math.abs(index - center) / center
        if (pinched) return .10 + (index % 2) * .08
        if (voiceState === "speaking") {
            var voiceWave = Math.abs(Math.sin(phase * 1.35 + index * .82))
            return .20 + voiceWave * .58 + centerWeight * .20
        }
        if (voiceState === "listening") {
            var breath = .5 + .5 * Math.sin(phase * .42)
            return .20 + breath * (.34 + centerWeight * .34)
        }
        if (voiceState === "processing") {
            var cursor = (phase * .34) % (barCount + 3) - 1.5
            var distance = Math.abs(index - cursor)
            return .16 + Math.max(0, 1 - distance / 2.2) * .78
        }
        if (actionActive) {
            var actionWave = .5 + .5 * Math.sin(phase * .48 + index * .62)
            return .18 + actionWave * .34 + centerWeight * .18
        }
        return .13 + centerWeight * .12
    }

    Timer {
        interval: 70; running: mouth.visible; repeat: true
        onTriggered: mouth.phase += 1
    }

    Row {
        anchors.centerIn: parent
        scale: mouth.pinched ? .78 : 1
        spacing: Math.max(3, mouth.width * .025)
        Behavior on scale { NumberAnimation { duration: 90; easing.type: Easing.OutQuad } }
        Repeater {
            model: mouth.barCount
            Rectangle {
                width: Math.max(4, mouth.width * .055)
                height: Math.max(width, mouth.height * mouth.barLevel(index))
                anchors.verticalCenter: parent.verticalCenter
                radius: width / 2
                color: mouth.mouthColor
                opacity: mouth.voiceState === "idle" && !mouth.actionActive ? .48 : .92
                Behavior on height { NumberAnimation { duration: 85; easing.type: Easing.OutQuad } }
                Behavior on opacity { NumberAnimation { duration: 180 } }
            }
        }
    }
}
