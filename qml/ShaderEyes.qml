import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Window 2.15

ApplicationWindow {
    id: eyes
    visible: true
    visibility: Window.FullScreen
    width: 1920; height: 1080
    color: "black"
    title: "KruitbosRos · Shader Eyes"
    property real shaderTime: 0
    property bool closing: false
    property real gazeX: 0
    property real eyeScale: 1.0
    property bool blinking: false
    property bool leftPinched: false
    property bool rightPinched: false
    property bool pinchAngry: false
    property int recentPinches: 0
    property bool eyesSleeping: false
    property bool powerPressed: false
    property real batteryPercent: -1
    property bool speaking: false
    property real turnRate: 0
    property string mood: "awake"
    property string activity: "idle"
    property string activityLabel: "READY"
    property real expressionHeight: blinking ? .055
        : mood === "tired" ? .27
        : mood === "alert" ? .25
        : mood === "searching" ? .31
        : mood === "found" ? .45
        : mood === "gripping" ? .29
        : mood === "reaching" || mood === "happy" || mood === "command" || mood === "moving" || mood === "speaking" ? .33
        : mood === "low" ? .22 : .39
    property real leftTilt: recentPinches >= 5 || mood === "alert" || mood === "angry" ? 15 : pinchAngry ? 9 : mood === "tired" ? -8 : mood === "searching" ? -3 : 0
    property real rightTilt: recentPinches >= 5 || mood === "alert" || mood === "angry" ? -15 : pinchAngry ? -9 : mood === "tired" ? 8 : mood === "searching" ? 3 : 0
    property color eyeColor: mood === "alert" || recentPinches >= 5 ? "#ff4259" : pinchAngry ? "#ff944d" : mood === "found" ? "#79f2ae" : mood === "low" ? "#efb84a" : "#72caff"
    Shortcut { sequence: "F2"; onActivated: eyes.returnToStatus() }
    Timer { interval: 16; running: true; repeat: true; onTriggered: eyes.shaderTime += .016 }

    function post(path) {
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:8765" + path)
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.send("{}")
    }
    function returnToStatus() {
        if (closing) return
        closing = true
        post("/api/eyes/close")
        Qt.quit()
    }
    function clamp(value, minimum, maximum) { return Math.max(minimum, Math.min(maximum, value)) }
    function eyeHeight(side) {
        if (eyesSleeping || blinking || (side === "left" && leftPinched) || (side === "right" && rightPinched)) return .055
        if (pinchAngry) return .29
        return expressionHeight
    }
    function registerPinch(screenX, screenY) {
        // A pinch only counts when it starts over one of the two eyes, leaving
        // the rest of the CRT screen free for its normal controls.
        var localX = (screenX - screenSource.x) / screenSource.width
        var localY = (screenY - screenSource.y) / screenSource.height
        if (localY < .23 || localY > .77) return
        if (localX > .13 && localX < .48) pinchEye("left")
        else if (localX > .52 && localX < .87) pinchEye("right")
        else return
    }
    function pinchEye(side) {
        if (side === "left") {
            leftPinched = true
            leftPinchEnd.restart()
        } else {
            rightPinched = true
            rightPinchEnd.restart()
        }
        recentPinches += 1
        pinchWindow.restart()
        if (recentPinches >= 3) {
            pinchAngry = true
            angerEnd.restart()
        }
    }
    function refreshMood() {
        var xhr = new XMLHttpRequest()
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE || xhr.status < 200 || xhr.status >= 300) return
            try {
                var data = JSON.parse(xhr.responseText)
                var telemetry = data.telemetry || ({})
                var motion = telemetry.motion || ({})
                var battery = telemetry.battery || ({})
                var moodMessage = telemetry.mood || ({})
                var activityMessage = telemetry.activity || ({})
                var system = data.system || ({})
                eyes.turnRate = Number(motion.angular_dps || 0)
                eyes.speaking = Boolean((telemetry.speech || {}).speaking)
                if (battery.available && isFinite(Number(battery.percent))) eyes.batteryPercent = eyes.clamp(Number(battery.percent), 0, 100)
                eyes.activity = String(activityMessage.state || "idle")
                eyes.activityLabel = String(activityMessage.label || "READY")
                if (eyes.recentPinches >= 3) eyes.mood = "angry"
                else if (eyes.activity === "alert") eyes.mood = "alert"
                else if (!(data.ros || {}).online) eyes.mood = "tired"
                else if (eyes.speaking) eyes.mood = "speaking"
                else if (battery.available && Number(battery.percent) <= 15) eyes.mood = "low"
                else if (Number(system.temperature || 0) >= 75) eyes.mood = "tired"
                else if (["gripping", "found", "searching", "reaching"].indexOf(eyes.activity) >= 0) eyes.mood = eyes.activity
                else if (Math.abs(Number(motion.linear_mps || 0)) > .02 || Math.abs(eyes.turnRate) > 2) eyes.mood = "moving"
                else if ((telemetry.command || {}).active) eyes.mood = "command"
                else if (moodMessage.available && ["happy", "tired", "angry"].indexOf(String(moodMessage.name)) >= 0) eyes.mood = String(moodMessage.name)
                else eyes.mood = "awake"
                if (eyes.mood === "searching") eyes.gazeX = (Math.random() * 2 - 1) * screenSource.width * .045
                else if (Math.abs(eyes.turnRate) > .1) eyes.gazeX = eyes.clamp(eyes.turnRate * 1.6, -screenSource.width * .05, screenSource.width * .05)
            } catch (_) {}
        }
        xhr.open("GET", "http://127.0.0.1:8765/api/status")
        xhr.send()
    }
    function blink() { eyes.blinking = true; blinkEnd.restart() }
    Timer { interval: 1000; running: true; repeat: true; onTriggered: eyes.refreshMood() }
    Timer { interval: 4200; running: !eyes.eyesSleeping; repeat: true; onTriggered: eyes.blink() }
    Timer { interval: 5100; running: !eyes.eyesSleeping; repeat: true; onTriggered: { if (Math.abs(eyes.turnRate) < .1) { eyes.gazeX = (Math.random() * 2 - 1) * screenSource.width * .026; gazeHome.restart() }; eyes.eyeScale = eyes.speaking ? 1.055 : .975 + Math.random() * .05; scaleHome.restart() } }
    Timer { id: blinkEnd; interval: 135; onTriggered: eyes.blinking = false }
    Timer { id: leftPinchEnd; interval: 260; onTriggered: eyes.leftPinched = false }
    Timer { id: rightPinchEnd; interval: 260; onTriggered: eyes.rightPinched = false }
    Timer { id: pinchWindow; interval: 3200; onTriggered: eyes.recentPinches = 0 }
    Timer { id: angerEnd; interval: 4200; onTriggered: { eyes.pinchAngry = false; eyes.recentPinches = 0 } }
    Timer { id: gazeHome; interval: 900; onTriggered: { if (Math.abs(eyes.turnRate) < .1) eyes.gazeX = 0 } }
    Timer { id: scaleHome; interval: 820; onTriggered: eyes.eyeScale = 1.0 }

    Item {
        id: frame
        anchors.fill: parent
        Rectangle {
            x: frame.width * .0432; y: frame.height * .086
            width: frame.width * .9135; height: frame.height * .704
            color: "#020b13"
        }
        Item {
            id: screenSource
            x: frame.width * .0432; y: frame.height * .086
            width: frame.width * .9135; height: frame.height * .704
            visible: false
            Rectangle {
                width: parent.width * .285 * eyes.eyeScale; height: parent.height * eyes.eyeHeight("left") * eyes.eyeScale
                x: parent.width * .18 + eyes.gazeX - (width - parent.width * .285) / 2; y: (parent.height - height) / 2
                radius: eyes.mood === "angry" || eyes.mood === "tired" ? height * .18 : height * .42; color: eyes.eyeColor; rotation: eyes.leftTilt
                Behavior on x { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
                Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
                Behavior on height { NumberAnimation { duration: 120; easing.type: Easing.OutQuad } }
                Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
            }
            Rectangle {
                width: parent.width * .285 * eyes.eyeScale; height: parent.height * eyes.eyeHeight("right") * eyes.eyeScale
                x: parent.width * .535 + eyes.gazeX - (width - parent.width * .285) / 2; y: (parent.height - height) / 2
                radius: eyes.mood === "angry" || eyes.mood === "tired" ? height * .18 : height * .42; color: eyes.eyeColor; rotation: eyes.rightTilt
                Behavior on x { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }
                Behavior on width { NumberAnimation { duration: 420; easing.type: Easing.OutCubic } }
                Behavior on height { NumberAnimation { duration: 120; easing.type: Easing.OutQuad } }
                Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
            }
        }
        ShaderEffectSource { id: eyeTexture; sourceItem: screenSource; live: true; hideSource: true }
        // Full-display CRT artifacts are separate from the eye bloom: rolling
        // scan brightness, fine phosphor grain and a faint moving interference
        // band make the dark screen feel alive too.
        ShaderEffect {
            id: crtArtifacts
            x: screenSource.x; y: screenSource.y; width: screenSource.width; height: screenSource.height
            property real time: eyes.shaderTime
            fragmentShader: "\n                varying highp vec2 qt_TexCoord0;\n                uniform lowp float qt_Opacity;\n                uniform highp float time;\n                highp float hash(highp vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }\n                void main() {\n                  highp vec2 uv = qt_TexCoord0;\n                  highp vec2 c = uv - vec2(.5);\n                  highp float vignette = 1.0 - .34 * dot(c, c);\n                  lowp float grain = (hash(floor(uv * vec2(900.0, 510.0) + vec2(time * 52.0, 0.0))) - .5) * .055;\n                  lowp float scan = (.5 + .5 * sin(uv.y * 950.0 + time * 9.0)) * .052;\n                  highp float sweepY = fract(time * .055);\n                  lowp float roll = smoothstep(.075, .0, abs(uv.y - sweepY)) * .095;\n                  lowp float intensity = max(.0, grain + scan + roll);\n                  gl_FragColor = vec4(vec3(.10, .62, 1.0) * intensity, intensity * vignette) * qt_Opacity;\n                }"
        }
        Text {
            anchors.horizontalCenter: screenSource.horizontalCenter; y: screenSource.y + screenSource.height * .83
            text: eyes.eyesSleeping ? "SLEEPING" : (eyes.recentPinches >= 5 ? "HEY! THAT TICKLES" : eyes.activityLabel)
            color: eyes.eyeColor; opacity: eyes.eyesSleeping ? .45 : .78; font.pixelSize: 15; font.bold: true; font.letterSpacing: 2
        }
        ShaderEffect {
            x: screenSource.x; y: screenSource.y; width: screenSource.width; height: screenSource.height
            property variant source: eyeTexture
            property real time: eyes.shaderTime
            fragmentShader: "\n                varying highp vec2 qt_TexCoord0;\n                uniform sampler2D source;\n                uniform lowp float qt_Opacity;\n                uniform highp float time;\n                void main() {\n                  highp vec2 c = qt_TexCoord0 - vec2(.5);\n                  highp float r2 = dot(c,c);\n                  highp vec2 uv = c * (1.0 + .10 * r2) + vec2(.5);\n                  lowp vec4 core = texture2D(source, uv);\n                  /* Feather the bright phosphor edge before bloom: no hard oval. */\n                  lowp float softCore = core.a * .42;\n                  softCore += texture2D(source, uv + vec2(.0035, .0)).a * .12;\n                  softCore += texture2D(source, uv - vec2(.0035, .0)).a * .12;\n                  softCore += texture2D(source, uv + vec2(.0, .006)).a * .11;\n                  softCore += texture2D(source, uv - vec2(.0, .006)).a * .11;\n                  lowp vec3 bloom = vec3(0.0);\n                  bloom += texture2D(source, uv + vec2(.005, .0)).rgb * .12; bloom += texture2D(source, uv - vec2(.005, .0)).rgb * .12;\n                  bloom += texture2D(source, uv + vec2(.0, .009)).rgb * .12; bloom += texture2D(source, uv - vec2(.0, .009)).rgb * .12;\n                  bloom += texture2D(source, uv + vec2(.010, .0)).rgb * .07; bloom += texture2D(source, uv - vec2(.010, .0)).rgb * .07;\n                  bloom += texture2D(source, uv + vec2(.0, .018)).rgb * .07; bloom += texture2D(source, uv - vec2(.0, .018)).rgb * .07;\n                  bloom += texture2D(source, uv + vec2(.008, .013)).rgb * .05; bloom += texture2D(source, uv + vec2(-.008, .013)).rgb * .05;\n                  bloom += texture2D(source, uv + vec2(.008, -.013)).rgb * .05; bloom += texture2D(source, uv + vec2(-.008, -.013)).rgb * .05;\n                  /* Wide, low-energy samples make a smooth background halo. */\n                  bloom += texture2D(source, uv + vec2(.024, .0)).rgb * .035; bloom += texture2D(source, uv - vec2(.024, .0)).rgb * .035;\n                  bloom += texture2D(source, uv + vec2(.0, .040)).rgb * .030; bloom += texture2D(source, uv - vec2(.0, .040)).rgb * .030;\n                  bloom += texture2D(source, uv + vec2(.020, .030)).rgb * .022; bloom += texture2D(source, uv + vec2(-.020, .030)).rgb * .022;\n                  bloom += texture2D(source, uv + vec2(.020, -.030)).rgb * .022; bloom += texture2D(source, uv + vec2(-.020, -.030)).rgb * .022;\n                  lowp float scan = .83 + .17 * sin(uv.y * 920.0 + time * 7.0);\n                  lowp float flicker = .96 + .04 * sin(time * 18.0);\n                  lowp float vignette = 1.0 - .28 * r2;\n                  lowp vec3 color = core.rgb * softCore * scan * flicker + bloom * .55;\n                  lowp float alpha = max(softCore, clamp(length(bloom) * .34, .0, .76));\n                  gl_FragColor = vec4(color * vignette, alpha) * qt_Opacity;\n                }"
        }
        // The 7-inch panel reports an ordinary fingertip as a single touch,
        // not as a two-finger PinchHandler gesture.  These generous targets
        // make a direct touch on each eye feel like closing that eye.
        MouseArea {
            x: screenSource.x + screenSource.width * .10; y: screenSource.y + screenSource.height * .18
            width: screenSource.width * .40; height: screenSource.height * .64
            onClicked: eyes.pinchEye("left")
        }
        MouseArea {
            x: screenSource.x + screenSource.width * .50; y: screenSource.y + screenSource.height * .18
            width: screenSource.width * .40; height: screenSource.height * .64
            onClicked: eyes.pinchEye("right")
        }
        PinchHandler {
            id: eyePinch
            target: null
            onActiveChanged: {
                if (active)
                    eyes.registerPinch(centroid.position.x, centroid.position.y)
            }
        }
        // These sprites fill the physical CRT frame's transparent control
        // cut-outs.  They stay outside the shader surface so the bezel itself
        // remains crisp and the live knob is free to rotate with telemetry.
        Image {
            x: frame.width * .0921875; y: frame.height * .831481481
            width: frame.width * .050520833; height: frame.height * .073148148
            source: eyes.powerPressed ? "../assets/crt-button-power-pressed.png"
                : (eyes.eyesSleeping ? "../assets/crt-button-power-sleep.png" : "../assets/crt-button-power-awake.png")
            fillMode: Image.PreserveAspectFit; smooth: true
        }
        Image { x: frame.width * .175; y: frame.height * .831; width: frame.width * .151; height: frame.height * .091; source: "../assets/crt-button-eyes-unpressed.png"; fillMode: Image.PreserveAspectFit; smooth: true }
        Image { x: frame.width * .642; y: frame.height * .831; width: frame.width * .152; height: frame.height * .091; source: "../assets/crt-button-status-unpressed.png"; fillMode: Image.PreserveAspectFit; smooth: true }
        Image {
            x: frame.width * .866666667; y: frame.height * .849074074
            width: frame.width * .041666667; height: frame.height * .062037037
            source: "../assets/crt-battery-knob.png"; fillMode: Image.PreserveAspectFit; smooth: true
            rotation: eyes.batteryPercent < 0 ? 0 : (eyes.batteryPercent - 20) * 2.7
            transformOrigin: Item.Center
            Behavior on rotation { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
        }
        // The bezel is the final visual layer; its cut-outs frame the sprites
        // above without letting them spill across the moulded plastic.
        Image { anchors.fill: parent; source: "../assets/crt-reference-overlay.png"; fillMode: Image.Stretch; smooth: true }
        MouseArea {
            x: frame.width * .075; y: frame.height * .81; width: frame.width * .085; height: frame.height * .11
            onPressed: eyes.powerPressed = true
            onReleased: { eyes.powerPressed = false; eyes.eyesSleeping = !eyes.eyesSleeping }
            onCanceled: eyes.powerPressed = false
        }
        MouseArea { x: frame.width * .63; y: frame.height * .81; width: frame.width * .18; height: frame.height * .11; onClicked: eyes.returnToStatus() }
    }
}
