import QtQuick 2.15

Item {
    id: face
    property string mood: "awake"
    property real turnRate: 0
    property bool performanceMode: false
    property real gazeOffset: 0
    property real scaleVariation: 1.0
    property bool blinking: false
    property bool sleeping: mood === "sleeping"
    property real eyeHeight: ((blinking || sleeping) ? height * .055
        : mood === "tired" ? height * .24
        : mood === "happy" ? height * .30
        : height * .39) * scaleVariation
    property real eyeY: (height - eyeHeight) / 2
    property real rotationLeft: mood === "angry" ? 10 : mood === "tired" ? -5 : 0
    property real rotationRight: mood === "angry" ? -10 : mood === "tired" ? 5 : 0

    function clamp(value, minimum, maximum) { return Math.max(minimum, Math.min(maximum, value)) }
    function blink() {
        if (sleeping) return
        blinking = true
        blinkClose.restart()
    }
    function updateGaze() {
        if (Math.abs(turnRate) > .1) {
            gazeOffset = clamp(turnRate * 1.6, -width * .05, width * .05)
            return
        }
        if (!performanceMode && !sleeping) {
            gazeOffset = (Math.random() * 2 - 1) * width * .025
            returnHome.restart()
        }
    }
    onTurnRateChanged: updateGaze()
    onMoodChanged: { if (mood === "command" || mood === "speaking") blink() }

    Rectangle {
        id: leftEye
        width: face.width * .285 * face.scaleVariation; height: face.eyeHeight
        x: face.width * .18 + face.gazeOffset - (width - face.width * .285) / 2; y: face.eyeY
        radius: height * .42; color: "#62bff4"; rotation: face.rotationLeft
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 115; easing.type: Easing.OutQuad } }
        Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        id: rightEye
        width: face.width * .285 * face.scaleVariation; height: face.eyeHeight
        x: face.width * .535 + face.gazeOffset - (width - face.width * .285) / 2; y: face.eyeY
        radius: height * .42; color: "#62bff4"; rotation: face.rotationRight
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 115; easing.type: Easing.OutQuad } }
        Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    }
    Timer { interval: performanceMode ? 11000 : 4800; running: face.visible && !sleeping; repeat: true; onTriggered: face.blink() }
    // A low-frequency life signal: two property changes, not a continuous
    // render loop. Busy mode makes it rarer and smaller.
    Timer { interval: performanceMode ? 11500 : 5400; running: face.visible && !sleeping; repeat: true; onTriggered: { face.scaleVariation = mood === "speaking" ? 1.035 : 0.97 + Math.random() * .06; sizeReset.restart() } }
    Timer { id: blinkClose; interval: 130; onTriggered: { face.blinking = false } }
    Timer { id: returnHome; interval: 950; onTriggered: { if (Math.abs(face.turnRate) <= .1) face.gazeOffset = 0 } }
    Timer { id: sizeReset; interval: performanceMode ? 1250 : 850; onTriggered: face.scaleVariation = 1.0 }
}
