import QtQuick 2.15

Item {
    id: face
    property string mood: "awake"
    property string activity: "idle"
    property string voiceState: "idle"
    property real turnRate: 0
    property bool performanceMode: false
    property real gazeOffset: 0
    property real scaleVariation: 1.0
    property real phosphorLevel: performanceMode ? .10 : .30
    property bool blinking: false
    property bool mouthPressed: false
    property bool whisperMode: false
    property bool sleeping: mood === "sleeping"
    property real displayScale: mood === "listening" ? 1.12 : scaleVariation
    property real eyeHeight: ((blinking || sleeping) ? height * .055
        : mood === "tired" ? height * .24
        : mood === "found" ? height * .45
        : mood === "gripping" ? height * .29
        : mood === "searching" ? height * .31
        : mood === "happy" ? height * .30
        : mood === "listening" ? height * .47
        : mood === "speaking" ? height * .31
        : height * .39) * displayScale
    property real eyeY: (height - eyeHeight) / 2 - height * .15
    property real rotationLeft: mood === "speaking" ? -14 : mood === "alert" || mood === "angry" ? 13 : mood === "tired" ? -5 : mood === "searching" ? -3 : 0
    property real rotationRight: mood === "speaking" ? 14 : mood === "alert" || mood === "angry" ? -13 : mood === "tired" ? 5 : mood === "searching" ? 3 : 0
    property color eyeColor: mood === "alert" ? "#ff5968" : mood === "found" ? "#79f2ae" : mood === "gripping" ? "#b685ff" : "#62bff4"
    signal mouthPinched()
    signal mouthLongPressed()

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
    function pinchMouth() {
        mouthPressed = true
        mouthRelease.restart()
        mouthPinched()
    }
    onTurnRateChanged: updateGaze()
    onMoodChanged: {
        if (mood === "command" || mood === "speaking") blink()
    }

    // These are deliberately native layered auras instead of blurred effects:
    // Qt's software backend keeps them visible in GNOME Remote Desktop/VNC.
    Rectangle {
        width: face.width * .50; height: face.height * .74
        x: face.width * .07 + face.gazeOffset; y: -face.height * .02
        radius: height * .39; color: "#075c9b"; opacity: face.phosphorLevel * .43
        Behavior on opacity { NumberAnimation { duration: 700 } }
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        width: face.width * .50; height: face.height * .74
        x: face.width * .43 + face.gazeOffset; y: -face.height * .02
        radius: height * .39; color: "#075c9b"; opacity: face.phosphorLevel * .43
        Behavior on opacity { NumberAnimation { duration: 700 } }
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        width: face.width * .40; height: face.height * .59
        x: face.width * .125 + face.gazeOffset; y: face.height * .055
        radius: height * .40; color: "#169fe8"; opacity: face.phosphorLevel * .62
        Behavior on opacity { NumberAnimation { duration: 650 } }
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    }
    Rectangle {
        width: face.width * .40; height: face.height * .59
        x: face.width * .475 + face.gazeOffset; y: face.height * .055
        radius: height * .40; color: "#169fe8"; opacity: face.phosphorLevel * .62
        Behavior on opacity { NumberAnimation { duration: 650 } }
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
    }

    Rectangle {
        id: leftEye
        width: face.width * .285 * face.displayScale; height: face.eyeHeight
        x: face.width * .18 + face.gazeOffset - (width - face.width * .285) / 2; y: face.eyeY
        radius: height * .42; color: face.eyeColor; rotation: face.rotationLeft
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 115; easing.type: Easing.OutQuad } }
        Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    }
    VoiceMouth {
        width: face.width * .25; height: face.height * .13
        anchors.horizontalCenter: parent.horizontalCenter
        y: face.height * .79
        voiceState: face.voiceState
        activity: face.activity
        mouthColor: face.whisperMode ? "#b9a3ff" : face.eyeColor
        pinched: face.mouthPressed
    }
    MouseArea {
        x: face.width * .34; y: face.height * .72
        width: face.width * .32; height: face.height * .23
        property bool held: false
        pressAndHoldInterval: 900
        onPressed: held = false
        onPressAndHold: { held = true; face.mouthLongPressed() }
        onClicked: { if (!held) face.pinchMouth() }
    }
    Rectangle {
        id: rightEye
        width: face.width * .285 * face.displayScale; height: face.eyeHeight
        x: face.width * .535 + face.gazeOffset - (width - face.width * .285) / 2; y: face.eyeY
        radius: height * .42; color: face.eyeColor; rotation: face.rotationRight
        Behavior on x { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
        Behavior on height { NumberAnimation { duration: 115; easing.type: Easing.OutQuad } }
        Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
    }
    Timer { interval: performanceMode ? 11000 : 4800; running: face.visible && !sleeping && mood !== "listening"; repeat: true; onTriggered: face.blink() }
    Timer { interval: 950; running: face.visible && !sleeping && mood === "listening"; repeat: true; triggeredOnStart: true; onTriggered: face.blink() }
    // A low-frequency life signal: two property changes, not a continuous
    // render loop. Busy mode makes it rarer and smaller.
    Timer { interval: performanceMode ? 11500 : 5400; running: face.visible && !sleeping; repeat: true; onTriggered: { face.scaleVariation = mood === "speaking" ? 1.035 : 0.97 + Math.random() * .06; sizeReset.restart() } }
    Timer { id: blinkClose; interval: 130; onTriggered: { face.blinking = false } }
    Timer { id: mouthRelease; interval: 320; onTriggered: face.mouthPressed = false }
    Timer { id: returnHome; interval: 950; onTriggered: { if (Math.abs(face.turnRate) <= .1) face.gazeOffset = 0 } }
    Timer { id: sizeReset; interval: performanceMode ? 1250 : 850; onTriggered: face.scaleVariation = 1.0 }
    SequentialAnimation on phosphorLevel {
        running: face.visible && !face.performanceMode && !face.sleeping; loops: Animation.Infinite
        NumberAnimation { to: face.mood === "speaking" ? .68 : .52; duration: 1400; easing.type: Easing.InOutSine }
        NumberAnimation { to: .30; duration: 1900; easing.type: Easing.InOutSine }
    }
}
