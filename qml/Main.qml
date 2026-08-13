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
    property int activePage: 0
    property bool busy: false
    property string eyeMood: "awake"
    property bool eyesSleeping: false
    property bool eyesButtonPressed: false
    property bool statusButtonPressed: false
    property double lastHistoryRequest: 0
    property string notice: "Connecting to robot telemetry…"
    property color cyan: "#24b8ff"
    property color mint: "#57db8e"
    property color panel: "#091d2e"

    function request(path, method, body, callback) {
        var xhr = new XMLHttpRequest()
        xhr.onreadystatechange = function() {
            if (xhr.readyState !== XMLHttpRequest.DONE) return
            if (xhr.status >= 200 && xhr.status < 300) {
                var result = ({})
                try { result = JSON.parse(xhr.responseText) } catch (_) {}
                callback(result, "")
            } else callback(null, "HTTP " + xhr.status)
        }
        xhr.open(method || "GET", "http://127.0.0.1:8765" + path)
        if (body !== undefined) xhr.setRequestHeader("Content-Type", "application/json")
        xhr.send(body === undefined ? null : JSON.stringify(body))
    }
    function refresh() {
        request("/api/status", "GET", undefined, function(data, error) {
            if (error) { notice = "Dashboard API unavailable · " + error; return }
            status = data || ({})
            telemetry = status.telemetry || ({})
            var system = status.system || ({})
            var load = Number((system.tegrastats || {}).cpu_percent || system.cpu_percent || 0)
            var memory = Number((system.memory || {}).percent || 0)
            busy = load > 55 || memory > 82
            eyeMood = deriveEyeMood(data || ({}))
            notice = busy ? "PERFORMANCE MODE · reduced visual effects" : "Live robot telemetry"
        })
        if (activePage === 1 && Date.now() - lastHistoryRequest > 10000) refreshHistory()
        if (activePage === 2) refreshServices()
    }
    function deriveEyeMood(data) {
        var telemetryData = data.telemetry || ({})
        var motion = telemetryData.motion || ({})
        var speech = telemetryData.speech || ({})
        var command = telemetryData.command || ({})
        var mood = telemetryData.mood || ({})
        var battery = telemetryData.battery || ({})
        var temperature = Number((data.system || {}).temperature || 0)
        if (!(data.ros || {}).online) return "offline"
        if (speech.speaking && speech.text) return "speaking"
        if (battery.available && Number(battery.percent) <= 15) return "tired"
        if (temperature >= 75) return "tired"
        if (Math.abs(Number(motion.linear_mps || 0)) > .02 || Math.abs(Number(motion.angular_dps || 0)) > 2) return "moving"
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
    function serviceColor(state) {
        if (state === "running" || state === "external") return mint
        if (state === "failed") return "#ff6978"
        if (state === "degraded") return "#f0ae36"
        if (state === "starting" || state === "stopping") return cyan
        return "#8098a8"
    }
    Component.onCompleted: refresh()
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
            Label { text: app.notice; color: app.busy ? "#f0ae36" : "#6896ae"; font.pixelSize: 14; font.bold: true }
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
                    EyesFace { anchors.fill: parent; mood: app.eyesSleeping ? "sleeping" : app.eyeMood; turnRate: Number(app.value("telemetry.motion.angular_dps", 0)); performanceMode: app.busy }
                    // One raster treatment spans the entire CRT display;
                    // neither eye owns a glow, scanline, or pixel background.
                    Repeater {
                        model: 74
                        Rectangle { x: 0; y: index * screen.height / 74; width: screen.width; height: 1; color: "#00060b"; opacity: .31 }
                    }
                    Rectangle {
                        id: phosphorWash
                        anchors.fill: parent; color: "#2c9ce2"; opacity: app.busy ? .025 : .045
                        SequentialAnimation on opacity {
                            running: screen.visible && !app.busy; loops: Animation.Infinite
                            NumberAnimation { to: .070; duration: 2600; easing.type: Easing.InOutSine }
                            NumberAnimation { to: .045; duration: 3100; easing.type: Easing.InOutSine }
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
        Item {
            GridLayout { anchors.fill: parent; columns: 4; columnSpacing: 16; rowSpacing: 16
                Metric { title: "CORE TEMP"; main: Number(app.value("system.temperature", 0)).toFixed(1) + " °C"; sub: "Jetson thermal sensors · 30 min"; accent: "#f0ae36"; historySamples: app.history.samples || []; historyField: "temperature_c" }
                Metric { title: "CPU LOAD"; main: Math.round(Number(app.value("system.tegrastats.cpu_percent", app.value("system.cpu_percent", 0)))) + " %"; sub: "Jetson CPU · 30 min"; accent: app.cyan; historySamples: app.history.samples || []; historyField: "cpu_percent" }
                Metric { title: "NETWORK"; main: app.value("network.wifi.connected", false) ? "CONNECTED" : "OFFLINE"; sub: app.value("network.wifi.ssid", "—"); accent: app.mint }
                Metric { title: "MISSION TIME"; main: app.value("server_uptime", 0) + " s"; sub: "Continuous system runtime"; accent: app.mint }
                Metric { title: "GPU LOAD"; main: Math.round(Number(app.value("system.tegrastats.gpu_percent", 0))) + " %"; sub: "Jetson GPU · GR3D · 30 min"; accent: "#bc7aff"; historySamples: app.history.samples || []; historyField: "gpu_percent" }
                Metric { title: "JETSON POWER"; main: app.value("system.jetson_power.available", false) ? Number(app.value("system.jetson_power.power_w", 0)).toFixed(1) + " W" : "—"; sub: "INA3221 · VDD_IN · 30 min"; accent: "#f1cf47"; historySamples: app.history.samples || []; historyField: "jetson_power_w" }
                Metric { Layout.columnSpan: 1; title: "ROBOT STATUS"; main: app.value("telemetry.speech.text", "Ready"); sub: "TTS · ROS messages"; accent: app.mint }
                Metric { title: "BATTERY"; main: app.value("telemetry.battery.available", false) ? Math.round(Number(app.value("telemetry.battery.percent", 0))) + " %" : "—"; sub: app.value("telemetry.battery.available", false) ? Number(app.value("telemetry.battery.voltage", 0)).toFixed(2) + " V · 30 min" : "Waiting for battery"; accent: app.cyan; historySamples: app.history.samples || []; historyField: "battery_voltage" }
            }
        }
        Item {
            ColumnLayout { anchors.fill: parent; spacing: 12
                RowLayout { Layout.fillWidth: true
                    Label { text: "ROBOT SERVICES"; color: "#d8effc"; font.pixelSize: 26; font.bold: true; font.letterSpacing: 3 }
                    Item { Layout.fillWidth: true }
                    Button { text: "START STANDARD"; onClicked: app.request("/api/service-profiles/standard/start", "POST", {}, function(){ app.refreshServices() }) }
                    Button { text: "STOP ROBOT STACK"; onClicked: app.request("/api/service-stack/stop", "POST", {confirm:true}, function(){ app.refreshServices() }) }
                }
                GridView { Layout.fillWidth: true; Layout.fillHeight: true; cellWidth: width / 3; cellHeight: 118; model: app.services
                    delegate: Rectangle { width: GridView.view.cellWidth - 12; height: GridView.view.cellHeight - 12; color: "#091d2e"; border.color: app.serviceColor(modelData.state); radius: 13
                        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: app.openService(modelData) }
                        Column { anchors.fill: parent; anchors.margins: 16; spacing: 7
                            Label { text: modelData.name; color: "#d9effc"; font.pixelSize: 18; font.bold: true; width: parent.width; elide: Text.ElideRight }
                            Label { text: String(modelData.state).toUpperCase() + " · " + modelData.diagnosis; color: app.serviceColor(modelData.state); font.pixelSize: 13; width: parent.width; elide: Text.ElideRight }
                        }
                        Button { anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.rightMargin: 14; anchors.bottomMargin: 12; width: 122; height: 37
                            text: (modelData.state === "stopped" || modelData.state === "failed") ? "▶ START" : "■ STOP"
                            onClicked: app.serviceAction(modelData.id, (modelData.state === "stopped" || modelData.state === "failed") ? "start" : "stop")
                            contentItem: Label { text: parent.text; color: app.cyan; font.pixelSize: 13; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { color: "#08253a"; border.color: app.cyan; radius: 8 }
                        }
                    }
                }
            }
        }
    }
    footer: Rectangle {
        id: nav; visible: app.activePage !== 0
        height: visible ? 84 : 0; color: "#071827"; border.color: "#163b55"; border.width: 1
        RowLayout { anchors.fill: parent; anchors.leftMargin: 28; anchors.rightMargin: 28; spacing: 16
            Repeater { model: ["[o_o]  EYES", "[|=|]  ROBOT STATUS", "[::]  SERVICES"]
                Button { Layout.fillWidth: true; Layout.preferredHeight: 56; text: modelData; checkable: true; checked: app.activePage === index
                    onClicked: { app.activePage = index; if (index === 1) app.refreshHistory(); if (index === 2) app.refreshServices() }
                    contentItem: Label { text: parent.text; color: parent.checked ? "#e7f7ff" : "#79b6dc"; font.pixelSize: 16; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { color: parent.checked ? "#087fca" : "#09233a"; border.color: parent.checked ? "#37b9ff" : "#275573"; radius: 12 }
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
