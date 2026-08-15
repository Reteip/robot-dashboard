import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import QtQml 2.15
import QtQuick.Window 2.15

ApplicationWindow {
    id: app
    visible: true
    visibility: Window.FullScreen
    width: 1920; height: 1080
    title: "KruitbosRos · Robot Overview"
    color: "#06111e"
    property var status: ({})
    property var telemetry: ({})
    property var history: ({})
    property var services: []
    property var selectedService: ({})
    property var selectedLog: []
    property string selectedModeTitle: ""
    property var selectedModeServices: []
    property int activePage: 1
    property string eyeMood: "awake"
    property bool eyesSleeping: false
    property bool eyesButtonPressed: false
    property bool statusButtonPressed: false
    property double lastHistoryRequest: 0
    property string notice: "Connecting to robot telemetry…"
    property color cyan: "#24b8ff"
    property color mint: "#57db8e"
    property color panel: "#091d2e"

    // Hardware/remote-desktop recovery navigation. These still reach the
    // focused kiosk even if a remote viewer has a rendering problem.
    Shortcut { sequence: "F1"; onActivated: app.openShaderEyes() }
    Shortcut { sequence: "F2"; onActivated: { app.activePage = 1; app.refreshHistory() } }
    Shortcut { sequence: "F3"; onActivated: { app.activePage = 2; app.refreshServices() } }

    function request(path, method, body, callback) {
        var xhr = new XMLHttpRequest()
        var finished = false
        function finish(data, error) {
            if (finished) return
            finished = true
            callback(data, error)
        }
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status >= 200 && xhr.status < 300) {
                var result = ({})
                try { result = JSON.parse(xhr.responseText) } catch (_) {}
                finish(result, "")
            } else finish(null, "HTTP " + xhr.status)
        }
        xhr.onerror = function() { finish(null, "Local dashboard API unavailable") }
        xhr.ontimeout = function() { finish(null, "Local dashboard API timed out") }
        xhr.open(method || "GET", "http://127.0.0.1:8765" + path)
        // Motion-critical stops first publish zero velocity and then allow the
        // ROS process group a graceful exit. Keep ordinary telemetry requests
        // quick, but wait long enough for service actions to report their real
        // result instead of showing a false timeout while Stop is succeeding.
        var serviceActionRequest = method === "POST" && path.indexOf("/api/services/") === 0
        xhr.timeout = serviceActionRequest ? 15000 : 4000
        if (body !== undefined) xhr.setRequestHeader("Content-Type", "application/json")
        xhr.send(body === undefined ? null : JSON.stringify(body))
    }
    function openShaderEyes() {
        request("/api/eyes/open", "POST", {}, function(_, error) {
            if (error) { notice = "Eyes renderer unavailable · " + error; activePage = 0 }
        })
    }
    function refresh() {
        request("/api/status", "GET", undefined, function(data, error) {
            if (error) { notice = "Dashboard API unavailable · " + error; return }
            status = data || ({})
            telemetry = status.telemetry || ({})
            var system = status.system || ({})
            eyeMood = deriveEyeMood(data || ({}))
            notice = "Live robot telemetry"
        })
        if (activePage === 1 && Date.now() - lastHistoryRequest > 10000) refreshHistory()
        if (activePage === 2) refreshServices()
        request("/api/eyes/state", "GET", undefined, function(data, error) {
            if (!error && !data.active && activePage === 0) { activePage = 1; refreshHistory() }
        })
    }
    function deriveEyeMood(data) {
        var telemetryData = data.telemetry || ({})
        var motion = telemetryData.motion || ({})
        var speech = telemetryData.speech || ({})
        var command = telemetryData.command || ({})
        var mood = telemetryData.mood || ({})
        var activity = telemetryData.activity || ({})
        var battery = telemetryData.battery || ({})
        var temperature = Number((data.system || {}).temperature || 0)
        if (activity.state === "alert") return "alert"
        if (!(data.ros || {}).online) return "offline"
        if (speech.speaking && speech.text) return "speaking"
        if (battery.available && Number(battery.percent) <= 15) return "tired"
        if (temperature >= 75) return "tired"
        if (Math.abs(Number(motion.linear_mps || 0)) > .02 || Math.abs(Number(motion.angular_dps || 0)) > 2) return "moving"
        if (["gripping", "found", "searching", "reaching"].indexOf(String(activity.state)) >= 0) return String(activity.state)
        if (command.active) return "command"
        if (mood.available && ["happy", "tired", "angry"].indexOf(String(mood.name)) >= 0) return String(mood.name)
        return "awake"
    }
    function refreshHistory() {
        lastHistoryRequest = Date.now()
        request("/api/history", "GET", undefined, function(data, error) {
            if (!error) history = data || ({})
        })
    }
    function refreshServices() {
        request("/api/services", "GET", undefined, function(data, error) {
            if (!error) services = (data || {}).services || []
        })
    }
    function serviceAction(id, action) {
        request("/api/services/" + encodeURIComponent(id) + "/" + action, "POST", {}, function(_, error) {
            notice = error ? (id + " · " + error) : (id + " · " + action.toUpperCase())
            refreshServices()
        })
    }
    function openService(service) {
        selectedService = service
        selectedLog = []
        request("/api/services/" + encodeURIComponent(service.id) + "/logs", "GET", undefined, function(data, error) {
            selectedLog = error ? ["Unable to load diagnostic output: " + error] : ((data || {}).lines || [])
        })
        serviceDetail.open()
    }
    function serviceById(id) {
        for (var i = 0; i < services.length; ++i) if (services[i].id === id) return services[i]
        return null
    }
    function openMode(title, ids) {
        selectedModeTitle = title
        var listed = []
        for (var i = 0; i < ids.length; ++i) {
            var service = serviceById(ids[i])
            if (service) listed.push(service)
        }
        selectedModeServices = listed
        modeDetail.open()
    }
    function refreshSelectedLog() {
        if (!serviceDetail.visible || !selectedService.id) return
        request("/api/services/" + encodeURIComponent(selectedService.id) + "/logs", "GET", undefined, function(data, error) {
            if (!error) selectedLog = (data || {}).lines || []
        })
    }
    function value(path, fallback) {
        var result = status
        var pieces = path.split(".")
        for (var index = 0; index < pieces.length; index++) {
            if (result === undefined || result === null) return fallback
            result = result[pieces[index]]
        }
        return result === undefined || result === null ? fallback : result
    }
    function uptime(seconds) {
        seconds = Math.max(0, Math.floor(Number(seconds) || 0))
        var h = Math.floor(seconds / 3600)
        var m = Math.floor(seconds % 3600 / 60)
        var s = seconds % 60
        return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s
    }
    function serviceColor(state) {
        if (state === "running" || state === "external") return mint
        if (state === "failed") return "#ff6978"
        if (state === "degraded") return "#f0ae36"
        if (state === "starting" || state === "stopping") return cyan
        return "#8098a8"
    }
    Component.onCompleted: {
        refresh()
        // Load the service model eagerly. This keeps Services drawable when it
        // is selected during kiosk startup as well as after normal navigation.
        refreshServices()
    }
    Timer { interval: 2000; running: true; repeat: true; onTriggered: app.refresh() }

    Rectangle { anchors.fill: parent; color: "#06111e" }
    Rectangle { anchors.fill: parent; color: "transparent"; border.color: "#123853"; border.width: 2; radius: 20 }
    // Static scan lines retain the CRT character without a continuous repaint.
    Repeater {
        model: 135
        Rectangle { x: 0; y: index * 8; width: app.width; height: 1; color: "#000000"; opacity: .16 }
    }

    header: Rectangle {
        visible: app.activePage !== 0
        height: visible ? 86 : 0; color: "#071827"; border.color: "#163b55"; border.width: 1
        RowLayout { anchors.fill: parent; anchors.leftMargin: 32; anchors.rightMargin: 32; spacing: 22
            Rectangle { width: 42; height: 32; color: "transparent"
                Row { anchors.centerIn: parent; spacing: 5
                    Repeater { model: 3; Rectangle { width: 7; height: [18,29,23][index]; radius: 3; color: app.cyan } }
                }
            }
            Label { text: "KRUITBOSROS / ROBOTICS"; color: "#bfe8ff"; font.pixelSize: 18; font.bold: true; font.letterSpacing: 2 }
            Item { Layout.fillWidth: true }
            Label { text: "MISSION " + app.uptime(app.value("server_uptime", 0)); color: "#82b5d2"; font.pixelSize: 14; font.bold: true; font.family: "monospace" }
            Label { text: app.notice; color: "#6896ae"; font.pixelSize: 13; font.bold: true }
            ToolButton { text: "↻"; font.pixelSize: 27; onClicked: app.refresh()
                contentItem: Label { text: parent.text; color: app.cyan; font.pixelSize: 27; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { color: "#0a263b"; border.color: "#237eae"; radius: 10 }
            }
            ToolButton { text: "⇥"; font.pixelSize: 24; onClicked: app.request("/api/exit", "POST", {}, function(){})
                contentItem: Label { text: parent.text; color: "#ff9b85"; font.pixelSize: 24; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { color: "#25161a"; border.color: "#9b493e"; radius: 10 }
            }
        }
    }

    StackLayout {
        anchors.fill: parent
        anchors.margins: app.activePage === 0 ? 0 : 28
        currentIndex: app.activePage
        // The CRT enclosure is shared with WebKit. Eyes are deliberately
        // plain here: CRT raster, scanlines and glow will be one display-wide
        // effect rather than a separate effect baked into each eye.
        Item {
            id: eyesPage
            Item {
                id: crtStage
                anchors.centerIn: parent
                width: Math.min(parent.width, parent.height * 16 / 9)
                height: width * 9 / 16
                Rectangle { anchors.fill: parent; color: "#000000" }
                Item {
                    id: screen
                    x: crtStage.width * .0432; y: crtStage.height * .086
                    width: crtStage.width * .9135; height: crtStage.height * .704
                    clip: true
                    Image { anchors.fill: parent; source: "../assets/crt-screen-texture.png"; fillMode: Image.Stretch; smooth: true }
                    EyesFace { anchors.fill: parent; mood: app.eyesSleeping ? "sleeping" : app.eyeMood; activity: String(app.value("telemetry.activity.state", "idle")); turnRate: Number(app.value("telemetry.motion.angular_dps", 0)); performanceMode: false }
                    // One raster treatment spans the entire CRT display;
                    // neither eye owns a glow, scanline, or pixel background.
                    Repeater {
                        model: 74
                        Rectangle { x: 0; y: index * screen.height / 74; width: screen.width; height: 1; color: "#00060b"; opacity: .31 }
                    }
                    Rectangle {
                        id: phosphorWash
                        anchors.fill: parent; color: "#168ed6"; opacity: .14
                        SequentialAnimation on opacity {
                            running: screen.visible; loops: Animation.Infinite
                            NumberAnimation { to: .26; duration: 1700; easing.type: Easing.InOutSine }
                            NumberAnimation { to: .14; duration: 2200; easing.type: Easing.InOutSine }
                        }
                    }
                    // A single moving electron beam makes the otherwise
                    // static raster feel alive without a shader or filter.
                    Rectangle {
                        id: scanSweep
                        width: screen.width; height: 2; x: 0; y: -height
                        color: "#b9eaff"; opacity: .48
                        SequentialAnimation on y {
                            running: screen.visible; loops: Animation.Infinite
                            NumberAnimation { from: -scanSweep.height; to: screen.height; duration: 3900; easing.type: Easing.InOutSine }
                            PauseAnimation { duration: 1100 }
                        }
                    }
                }
                Image { x: crtStage.width * .175; y: crtStage.height * .831; width: crtStage.width * .151; height: crtStage.height * .091; source: app.eyesButtonPressed ? "../assets/crt-button-eyes-pressed.png" : "../assets/crt-button-eyes-unpressed.png"; fillMode: Image.PreserveAspectFit; smooth: true }
                Image { x: crtStage.width * .642; y: crtStage.height * .831; width: crtStage.width * .152; height: crtStage.height * .091; source: app.statusButtonPressed ? "../assets/crt-button-status-pressed.png" : "../assets/crt-button-status-unpressed.png"; fillMode: Image.PreserveAspectFit; smooth: true }
                Image { anchors.fill: parent; source: "../assets/crt-reference-overlay.png"; fillMode: Image.Stretch; smooth: true }
            }
            // Tap targets follow the two controls already rendered in the
            // shared CRT artwork: refresh Eyes, or open Robot Status.
            MouseArea {
                width: crtStage.width * .16; height: crtStage.height * .10
                x: crtStage.x + crtStage.width * .17; y: crtStage.y + crtStage.height * .81
                onPressed: app.eyesButtonPressed = true
                onReleased: { app.eyesButtonPressed = false; app.eyesSleeping = !app.eyesSleeping; if (!app.eyesSleeping) app.refresh() }
            }
            MouseArea {
                width: crtStage.width * .17; height: crtStage.height * .10
                x: crtStage.x + crtStage.width * .63; y: crtStage.y + crtStage.height * .81
                onPressed: app.statusButtonPressed = true
                onReleased: { app.statusButtonPressed = false; app.activePage = 1; app.refreshHistory() }
            }
        }
        StatusView { status: app.status; history: app.history; cyan: app.cyan; mint: app.mint }
        ServicesView {
            services: app.services; cyan: app.cyan; mint: app.mint
            onOpenService: app.openService(service)
            onOpenMode: app.openMode(title, serviceIds)
            onServiceAction: app.serviceAction(serviceId, action)
            onStartStandard: app.request("/api/service-profiles/standard/start", "POST", {}, function(){ app.refreshServices() })
            onStopStack: app.request("/api/service-stack/stop", "POST", {confirm:true}, function(){ app.refreshServices() })
        }
    }
    footer: Rectangle {
        id: nav; visible: app.activePage !== 0
        height: visible ? 84 : 0; color: "#071827"; border.color: "#163b55"; border.width: 1
        RowLayout { anchors.fill: parent; anchors.leftMargin: 28; anchors.rightMargin: 28; spacing: 16
            Repeater { model: ["[o_o]  EYES", "[|=|]  ROBOT STATUS", "[::]  SERVICES"]
                Button { Layout.fillWidth: true; Layout.preferredHeight: 56; text: modelData; checkable: true; checked: app.activePage === index
                    onClicked: { if (index === 0) app.openShaderEyes(); else { app.activePage = index; if (index === 1) app.refreshHistory(); if (index === 2) app.refreshServices() } }
                    contentItem: Label { text: parent.text; color: parent.checked ? "#e7f7ff" : "#79b6dc"; font.pixelSize: 16; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { color: parent.checked ? "#087fca" : "#09233a"; border.color: parent.checked ? "#37b9ff" : "#275573"; radius: 12 }
                }
            }
        }
    }
    Dialog {
        id: modeDetail
        modal: true; focus: true
        width: Math.min(app.width - 160, 1140); height: Math.min(app.height - 170, 760)
        anchors.centerIn: Overlay.overlay
        padding: 22
        background: Rectangle { color: "#071827"; border.color: "#2b79a8"; border.width: 2; radius: 18 }
        header: Rectangle { height: 82; color: "#0a2032"; radius: 18
            RowLayout { anchors.fill: parent; anchors.leftMargin: 26; anchors.rightMargin: 18
                Column { Layout.fillWidth: true
                    Label { text: app.selectedModeTitle + " OPTIONS"; color: "#e0f4ff"; font.pixelSize: 27; font.bold: true }
                    Label { text: "Choose one operating mode, or run a map-save action"; color: "#83abc3"; font.pixelSize: 13 }
                }
                Button { text: "×"; width: 54; height: 50; onClicked: modeDetail.close()
                    contentItem: Label { text: parent.text; color: "#b7d9ef"; font.pixelSize: 30; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { color: "#102d42"; border.color: "#377397"; radius: 10 }
                }
            }
        }
        contentItem: GridLayout { columns: 2; columnSpacing: 14; rowSpacing: 14
            Repeater { model: app.selectedModeServices
                delegate: Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 104; radius: 10; color: "#091d2e"; border.color: app.serviceColor(modelData.state)
                    MouseArea { anchors.fill: parent; z: 0; cursorShape: Qt.PointingHandCursor; onClicked: { modeDetail.close(); app.openService(modelData) } }
                    Column { anchors.left: parent.left; anchors.right: actionButton.left; anchors.leftMargin: 16; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; spacing: 7
                        Text { text: modelData.name; color: "#def2ff"; font.pixelSize: 16; font.bold: true; width: parent.width; elide: Text.ElideRight }
                        Text { text: modelData.description || modelData.diagnosis || ""; color: "#7fa4b9"; font.pixelSize: 11; width: parent.width; elide: Text.ElideRight }
                        Text { text: String(modelData.state).toUpperCase() + "  ·  " + (modelData.diagnosis || ""); color: app.serviceColor(modelData.state); font.pixelSize: 10; font.bold: true; width: parent.width; elide: Text.ElideRight }
                    }
                    Button { id: actionButton; anchors.right: parent.right; anchors.rightMargin: 13; anchors.verticalCenter: parent.verticalCenter; width: 112; height: 48
                        enabled: !["starting", "stopping", "unavailable"].includes(modelData.state)
                        property bool canStart: modelData.state === "stopped" || modelData.state === "failed"
                        text: modelData.group === "mapping_action" ? "▶ RUN" : (canStart ? "▶ START" : "■ STOP")
                        onClicked: { app.serviceAction(modelData.id, canStart ? "start" : "stop"); modeDetail.close() }
                        contentItem: Text { text: parent.text; color: parent.enabled ? app.serviceColor(modelData.state) : "#607786"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                        background: Rectangle { radius: 8; color: "#0a2335"; border.color: parent.enabled ? app.serviceColor(modelData.state) : "#405464" }
                    }
                }
            }
        }
    }
    Dialog {
        id: serviceDetail
        modal: true; focus: true
        width: Math.min(app.width - 72, 1760); height: Math.min(app.height - 72, 920)
        anchors.centerIn: Overlay.overlay
        padding: 22
        background: Rectangle { color: "#071827"; border.color: "#2b79a8"; border.width: 2; radius: 18 }
        header: Rectangle { height: 82; color: "#0a2032"; radius: 18
            RowLayout { anchors.fill: parent; anchors.leftMargin: 26; anchors.rightMargin: 18
                Column { Layout.fillWidth: true
                    Label { text: app.selectedService.name || "SERVICE"; color: "#e0f4ff"; font.pixelSize: 27; font.bold: true }
                    Label { text: String(app.selectedService.state || "").toUpperCase() + " · " + (app.selectedService.diagnosis || ""); color: app.serviceColor(app.selectedService.state); font.pixelSize: 14; font.bold: true }
                }
                Button { text: "×"; width: 54; height: 50; onClicked: serviceDetail.close()
                    contentItem: Label { text: parent.text; color: "#b7d9ef"; font.pixelSize: 30; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { color: "#102d42"; border.color: "#377397"; radius: 10 }
                }
            }
        }
        contentItem: ColumnLayout { spacing: 16
            GridLayout { Layout.fillWidth: true; columns: 3; columnSpacing: 12; rowSpacing: 12
                Repeater { model: [
                    ["PID", app.selectedService.pid || "—"],
                    ["UPTIME", app.selectedService.uptime_seconds ? app.selectedService.uptime_seconds + " s" : "—"],
                    ["AUTOSTART", app.selectedService.autostart ? "ENABLED" : "DISABLED"],
                    ["DEPENDENCIES", (app.selectedService.dependencies || []).join(" · ") || "NONE"],
                    ["ROS NODES", (app.selectedService.present_nodes || []).join(" · ") || "—"],
                    ["LOG", app.selectedService.log || "—"]
                ]
                    delegate: Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 68; color: "#091d2e"; border.color: "#1d4a67"; radius: 9
                        Column { anchors.fill: parent; anchors.margins: 10
                            Text { text: modelData[0]; color: "#739bb5"; font.pixelSize: 11; font.bold: true }
                            Text { text: modelData[1]; color: "#d5edfb"; font.pixelSize: 14; width: parent.width; elide: Text.ElideMiddle }
                        }
                    }
                }
            }
            GridLayout { visible: (app.selectedService.children || []).length > 0; Layout.fillWidth: true; columns: Math.min(3, Math.max(1, (app.selectedService.children || []).length)); columnSpacing: 10; rowSpacing: 10
                Repeater { model: app.selectedService.children || []
                    delegate: Button { Layout.fillWidth: true; Layout.preferredHeight: 52
                        property var child: app.serviceById(modelData)
                        text: child ? (child.name + "  ·  " + String(child.state).toUpperCase()) : modelData
                        onClicked: { if (child) app.openService(child) }
                        contentItem: Text { text: parent.text; color: child ? app.serviceColor(child.state) : "#7d9daf"; font.pixelSize: 11; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                        background: Rectangle { radius: 8; color: "#0a2234"; border.color: child ? app.serviceColor(child.state) : "#27516a" }
                    }
                }
            }
            Label { text: "RECENT OUTPUT"; color: "#86b7d4"; font.pixelSize: 14; font.bold: true; font.letterSpacing: 2 }
            TextArea { Layout.fillWidth: true; Layout.fillHeight: true; readOnly: true; selectByMouse: true; text: app.selectedLog.join("\n"); color: "#d4e8f5"; font.family: "Monospace"; font.pixelSize: 15; wrapMode: TextEdit.Wrap; horizontalAlignment: Text.AlignLeft; verticalAlignment: Text.AlignTop
                background: Rectangle { color: "#020c15"; border.color: "#174967"; radius: 10 }
            }
            RowLayout { Layout.fillWidth: true; spacing: 14
                Button { Layout.fillWidth: true; Layout.preferredHeight: 58; text: (app.selectedService.state === "stopped" || app.selectedService.state === "failed") ? "▶ START" : "■ STOP"; onClicked: app.serviceAction(app.selectedService.id, (app.selectedService.state === "stopped" || app.selectedService.state === "failed") ? "start" : "stop") }
                Button { Layout.fillWidth: true; Layout.preferredHeight: 58; text: "↻ RESTART"; onClicked: app.serviceAction(app.selectedService.id, "restart") }
                Button { Layout.fillWidth: true; Layout.preferredHeight: 58; text: app.selectedService.autostart ? "BOOT: ON" : "BOOT: OFF"; onClicked: app.request("/api/services/" + encodeURIComponent(app.selectedService.id) + "/autostart", "POST", {enabled: !app.selectedService.autostart}, function(_, error) { if (!error) app.refreshServices() }) }
            }
        }
        Timer { interval: 5000; running: serviceDetail.visible; repeat: true; onTriggered: app.refreshSelectedLog() }
    }
}
