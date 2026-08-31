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
    property var selectedModeIds: []
    property var selectedModeServices: {
        var listed = []
        for (var i = 0; i < selectedModeIds.length; ++i) {
            var found = serviceById(selectedModeIds[i])
            if (found) listed.push(found)
        }
        return listed
    }
    property int activePage: 1
    property string eyeMood: "awake"
    property string voiceState: "idle"
    property string voiceActivity: "idle"
    property bool eyesSleeping: false
    property bool whisperMode: false
    property bool eyesButtonPressed: false
    property bool statusButtonPressed: false
    property bool standardStartBusy: false
    property string standardBusyAction: ""
    property string pendingServiceId: ""
    property string pendingServiceAction: ""
    property bool standingBy: false
    property bool standbyBusy: false
    property bool wakingUp: false
    property bool standbyActionBusy: false
    property var wakingServiceIds: []
    property int standbyIdleMinutes: 15
    property string lightPreset: "auto"
    property int lightBrightness: 100
    property bool mapSaveBusy: false
    property string resumeConfirmMode: ""
    property bool mapSaveSucceeded: false
    property string mapSaveMessage: ""
    property string navigationPlacement: "goal"
    property string navigationMessage: "Select a tool, then tap or drag on the map to set heading"
    property var navigationWaypoints: []
    property var navigationStartMarker: ({})
    property var navigationGoalMarker: ({})
    property var navigationLibrary: []
    property string navigationMapId: ""
    property var mapProfiles: ({})
    property var dockStatus: ({})
    property bool mapProfileBusy: false
    property string mapProfileMessage: ""
    property string mapProfileConfirmId: ""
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
    Shortcut { sequence: "Space"; onActivated: app.wakeVoice() }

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
            } else {
                var detail = ""
                try { detail = String((JSON.parse(xhr.responseText) || {}).error || "") } catch (_) {}
                finish(null, detail || ("HTTP " + xhr.status))
            }
        }
        xhr.onerror = function() { finish(null, "Local dashboard API unavailable") }
        xhr.ontimeout = function() { finish(null, "Local dashboard API timed out") }
        xhr.open(method || "GET", "http://127.0.0.1:8765" + path)
        // Motion-critical stops first publish zero velocity and then allow the
        // ROS process group a graceful exit. Keep ordinary telemetry requests
        // quick, but wait long enough for service actions to report their real
        // result instead of showing a false timeout while Stop is succeeding.
        var navigationRequest = method === "POST" && path.indexOf("/api/navigation/") === 0
        var serviceActionRequest = method === "POST" && (path.indexOf("/api/services/") === 0 || path === "/api/map/save" || path === "/api/explore/save-stop" || path === "/api/explore/resume")
        var stackActionRequest = method === "POST" && (path.indexOf("/api/service-profiles/") === 0 || path.indexOf("/api/service-stack/") === 0 || path === "/api/standby/enter" || path === "/api/standby/exit")
        xhr.timeout = stackActionRequest ? 120000 : navigationRequest ? 25000 : serviceActionRequest ? 15000 : 4000
        if (body !== undefined) xhr.setRequestHeader("Content-Type", "application/json")
        xhr.send(body === undefined ? null : JSON.stringify(body))
    }
    function openShaderEyes() {
        request("/api/eyes/open", "POST", {}, function(_, error) {
            if (error) { notice = "Eyes renderer unavailable · " + error; activePage = 0 }
        })
    }
    function wakeVoice() {
        notice = "Voice wake requested · speak after the acknowledgement"
        request("/api/voice/wake", "POST", {}, function(_, error) {
            if (error) notice = "Voice wake failed · " + error
        })
    }
    function toggleEyesSleep() {
        eyesSleeping = !eyesSleeping
        request(eyesSleeping ? "/api/face/sleep" : "/api/face/wake", "POST", {}, function() {})
    }
    function toggleWhisperMode() {
        whisperMode = !whisperMode
        request(whisperMode ? "/api/face/whisper-on" : "/api/face/whisper-off", "POST", {}, function() {})
    }
    function refresh() {
        request("/api/status", "GET", undefined, function(data, error) {
            if (error) { notice = "Dashboard API unavailable · " + error; return }
            status = data || ({})
            telemetry = status.telemetry || ({})
            var light = telemetry.light || ({})
            lightPreset = String(light.preset || lightPreset)
            lightBrightness = Number(light.brightness || lightBrightness)
            var navigation = telemetry.navigation || ({})
            if (selectedModeTitle === "NAVIGATION" && navigation.available) {
                var detail = navigation.label || "NAVIGATION"
                if (navigation.action === "waypoints" && navigation.state === "navigating") detail += " · waypoint " + (Number(navigation.current_waypoint || 0) + 1)
                if (navigation.distance_remaining_m !== null && navigation.distance_remaining_m !== undefined) detail += " · " + Number(navigation.distance_remaining_m).toFixed(1) + " m left"
                navigationMessage = detail
            }
            var system = status.system || ({})
            eyeMood = deriveEyeMood(data || ({}))
            notice = "Live robot telemetry"
        })
        if (activePage === 1 && Date.now() - lastHistoryRequest > 10000) refreshHistory()
        if (activePage === 2) refreshServices()
        request("/api/eyes/state", "GET", undefined, function(data, error) {
            if (!error && !data.active && activePage === 0) { activePage = 1; refreshHistory() }
        })
        pollStandby()
    }
    function refreshVoice() {
        request("/api/voice/state", "GET", undefined, function(data, error) {
            if (error) return
            var speech = (data || {}).speech || ({})
            var nextState = String(speech.state || "idle")
            voiceActivity = String(((data || {}).activity || {}).state || "idle")
            voiceState = nextState
            if (nextState === "listening") eyeMood = "listening"
            else if (nextState === "speaking" || speech.speaking) eyeMood = "speaking"
            else if (eyeMood === "listening" || eyeMood === "speaking") eyeMood = "awake"
        })
    }
    // Standby: any screen touch resets the idle clock and, while asleep,
    // wakes the robot immediately (see the full-screen activity MouseArea
    // below). The Services view exposes a manual Standby button that always
    // forces the active task to cancel first (server-side), regardless of
    // idle time.
    function pollStandby() {
        request("/api/standby", "GET", undefined, function(data, error) {
            if (error) return
            var payload = data || ({})
            standbyBusy = !!payload.busy
            var nowStandingBy = !!payload.standing_by
            if (nowStandingBy) wakingUp = false
            standingBy = nowStandingBy
        })
        if (wakingUp && wakingServiceIds.length > 0) {
            request("/api/services", "GET", undefined, function(data, error) {
                if (error) return
                var list = (data || {}).services || []
                var pending = false
                for (var i = 0; i < wakingServiceIds.length && !pending; ++i) {
                    for (var j = 0; j < list.length; ++j) {
                        if (list[j].id === wakingServiceIds[i] && list[j].state === "starting") { pending = true; break }
                    }
                }
                if (!pending) { wakingUp = false; wakingServiceIds = [] }
            })
        }
    }
    function registerTouchActivity() {
        request("/api/activity/touch", "POST", {}, function() {})
        if (standingBy) wakeFromStandby()
    }
    function summarizePartialErrors(data) {
        var errors = (data || {}).errors || []
        if (!errors.length) return ""
        var parts = []
        for (var i = 0; i < errors.length; ++i) parts.push(String(errors[i].service || "?") + ": " + String(errors[i].error || "failed"))
        return parts.join(" · ")
    }
    function wakeFromStandby() {
        if (!standingBy || wakingUp) return
        wakingUp = true
        notice = "Waking up…"
        request("/api/standby/exit", "POST", {}, function(data, error) {
            if (error) { wakingUp = false; notice = "Wake failed · " + error; return }
            wakingServiceIds = (data || {}).restored || []
            standingBy = false
            var partial = summarizePartialErrors(data)
            notice = partial ? ("Awake, but with issues · " + partial) : (wakingServiceIds.length ? "Waking up · restoring " + wakingServiceIds.length + " service(s)…" : "Awake")
            refreshServices()
        })
    }
    function enterStandby() {
        if (standbyActionBusy || standingBy) return
        standbyActionBusy = true
        notice = "Entering standby…"
        request("/api/standby/enter", "POST", {reason: "manual"}, function(data, error) {
            standbyActionBusy = false
            if (error) { notice = "Standby failed · " + error; return }
            standingBy = true
            var partial = summarizePartialErrors(data)
            notice = partial ? ("Standby, but with issues · " + partial) : "Standby · services stopped"
            refreshServices()
        })
    }
    function fetchStandbyConfig() {
        request("/api/standby/config", "GET", undefined, function(data, error) {
            if (!error) standbyIdleMinutes = Number((data || {}).idle_timeout_minutes || standbyIdleMinutes)
        })
    }
    function setStandbyIdleMinutes(minutes) {
        request("/api/standby/config", "POST", {idle_timeout_minutes: minutes}, function(data, error) {
            if (error) { notice = "Standby timeout update failed · " + error; return }
            standbyIdleMinutes = Number((data || {}).idle_timeout_minutes || minutes)
            notice = "Standby idle timeout · " + standbyIdleMinutes + " min"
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
        if (String(speech.state || "idle") === "listening") return "listening"
        if (String(speech.state || "idle") === "speaking" || speech.speaking) return "speaking"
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
        if (pendingServiceId.length > 0) return
        pendingServiceId = id
        pendingServiceAction = action
        notice = (action === "start" ? "Starting " : action === "stop" ? "Stopping " : "Restarting ") + id + "…"
        var path = id === "save_map" && action === "start" ? "/api/map/save" : "/api/services/" + encodeURIComponent(id) + "/" + action
        request(path, "POST", {}, function(data, error) {
            pendingServiceId = ""
            pendingServiceAction = ""
            notice = error ? (id + " · " + error) : (id === "save_map" ? "Map saved · " + ((data || {}).yaml || "~/map/latest.yaml") : id + " · " + action.toUpperCase())
            refreshServices()
        })
    }
    function startStandard() {
        standardStackAction("start")
    }
    function standardStackAction(action) {
        if (standardStartBusy) return
        standardStartBusy = true
        standardBusyAction = action === "restart" ? "Restarting" : action === "stop" ? "Stopping" : "Starting"
        notice = standardBusyAction + " standard robot services…"
        var path = action === "stop" ? "/api/service-stack/stop" : "/api/service-profiles/standard/" + action
        var body = action === "stop" ? {confirm:true} : {}
        request(path, "POST", body, function(_, error) {
            standardStartBusy = false
            standardBusyAction = ""
            notice = error ? ("Standard " + action + " failed · " + error) : (action === "stop" ? "Robot stack stopped" : "Standard robot services " + (action === "restart" ? "restarted" : "started"))
            refreshServices()
        })
    }
    function rebootMinimalOnce() {
        if (standardStartBusy) return
        standardStartBusy = true
        standardBusyAction = "Rebooting"
        notice = "Arming one-time minimal startup and rebooting…"
        request("/api/reboot/minimal-once", "POST", {}, function(_, error) {
            standardStartBusy = false
            standardBusyAction = ""
            notice = error ? ("Minimal reboot failed · " + error) : "Rebooting into one-time minimal startup mode…"
            refreshServices()
        })
    }
    function setLightPreset(preset, brightness) {
        lightPreset = preset
        lightBrightness = brightness
        request("/api/lights", "POST", {preset:preset, brightness:brightness}, function(data, error) {
            if (error) { notice = "Light control failed · " + error; return }
            lightPreset = String((data || {}).preset || preset)
            lightBrightness = Number((data || {}).brightness || brightness)
            lightDialog.message = "Active · " + String((data || {}).label || preset) + " · " + lightBrightness + "%"
            notice = "RGB strip · " + String((data || {}).label || preset)
        })
    }
    function saveMap() {
        if (mapSaveBusy) return
        mapSaveBusy = true
        mapSaveSucceeded = false
        mapSaveMessage = "Saving the current occupancy grid…"
        request("/api/map/save", "POST", {}, function(data, error) {
            mapSaveBusy = false
            mapSaveSucceeded = !error
            mapSaveMessage = error ? ("Save failed · " + error) : ("Saved · " + ((data || {}).yaml || "~/map/latest.yaml"))
            notice = mapSaveMessage
        })
    }
    function saveAndStopExplore() {
        if (mapSaveBusy) return
        mapSaveBusy = true
        mapSaveSucceeded = false
        mapSaveMessage = "Saving map and pose graph, then stopping…"
        request("/api/explore/save-stop", "POST", {}, function(data, error) {
            mapSaveBusy = false
            var errors = (data || {}).errors || []
            mapSaveSucceeded = !error && errors.length === 0
            mapSaveMessage = error ? ("Save & Stop failed · " + error) : errors.length ? ("Stopped with save warning · " + errors[0]) : ("Saved and stopped · " + ((data || {}).yaml || "~/map/latest.yaml"))
            notice = mapSaveMessage
            refreshServices()
        })
    }
    function resumeExplore(mode) {
        if (pendingServiceId.length > 0) return
        if (resumeConfirmMode !== mode) {
            resumeConfirmMode = mode
            notice = mode === "saved_pose" ? "Place the robot near its saved stop location, then press RESUME again" : "Place the robot at the original map starting location, then press RESUME again"
            return
        }
        resumeConfirmMode = ""
        pendingServiceId = "explore"
        pendingServiceAction = "start"
        notice = "Loading saved map and relocating…"
        request("/api/explore/resume", "POST", {mode:mode}, function(_, error) {
            pendingServiceId = ""
            pendingServiceAction = ""
            notice = error ? ("Resume failed · " + error) : "Saved exploration is resuming"
            refreshServices()
        })
    }
    function navigationPose(normalizedX, normalizedY, headingX, headingY) {
        var mapData = value("telemetry.map", ({}))
        var size = mapData.size_m || [0, 0]
        var origin = mapData.origin || [0, 0, 0]
        var localX = normalizedX * Number(size[0] || 0)
        var localY = (1 - normalizedY) * Number(size[1] || 0)
        var originYaw = Number(origin[2] || 0)
        var x = Number(origin[0] || 0) + Math.cos(originYaw) * localX - Math.sin(originYaw) * localY
        var y = Number(origin[1] || 0) + Math.sin(originYaw) * localX + Math.cos(originYaw) * localY
        var dx = (headingX - normalizedX) * Number(size[0] || 0)
        var dy = -(headingY - normalizedY) * Number(size[1] || 0)
        var yaw = Math.sqrt(dx * dx + dy * dy) > 0.08 ? originYaw + Math.atan2(dy, dx) : 0
        return {x:x, y:y, yaw:yaw, nx:normalizedX, ny:normalizedY}
    }
    function navigationDisplayPoint(point) {
        var mapData = value("telemetry.map", ({}))
        var size = mapData.size_m || [1, 1]
        var origin = mapData.origin || [0, 0, 0]
        var dx = Number(point.x || 0) - Number(origin[0] || 0)
        var dy = Number(point.y || 0) - Number(origin[1] || 0)
        var yaw = Number(origin[2] || 0)
        var localX = Math.cos(yaw) * dx + Math.sin(yaw) * dy
        var localY = -Math.sin(yaw) * dx + Math.cos(yaw) * dy
        return {x:Number(point.x || 0), y:Number(point.y || 0), yaw:Number(point.yaw || 0), nx:localX / Math.max(.001, Number(size[0] || 1)), ny:1 - localY / Math.max(.001, Number(size[1] || 1))}
    }
    function sendNavigationPoint(normalizedX, normalizedY, headingX, headingY) {
        var point = navigationPose(normalizedX, normalizedY, headingX, headingY)
        if (navigationPlacement === "waypoint") {
            var route = navigationWaypoints.slice(0)
            route.push(point)
            navigationWaypoints = route
            navigationMessage = "Waypoint " + route.length + " added · add more or RUN ROUTE"
            return
        }
        if (navigationPlacement === "goal") {
            navigationGoalMarker = point
            navigationMessage = "Target selected · press GO TO TARGET"
            return
        }
        navigationMessage = "Setting robot start pose…"
        request("/api/navigation/initial-pose", "POST", {x:point.x, y:point.y, yaw:point.yaw}, function(_, error) {
            navigationMessage = error ? ("Localization failed · " + error) : "Start pose set · now pick a target or build a route"
            if (!error) { navigationStartMarker = point; navigationPlacement = "goal" }
        })
    }
    function undoWaypoint() {
        if (!navigationWaypoints.length) return
        navigationWaypoints = navigationWaypoints.slice(0, navigationWaypoints.length - 1)
        navigationMessage = navigationWaypoints.length ? (navigationWaypoints.length + " waypoint(s) queued") : "Waypoint route cleared"
    }
    function clearWaypoints() {
        navigationWaypoints = []
        navigationMessage = "Waypoint route cleared"
    }
    function runWaypoints() {
        if (!navigationWaypoints.length) { navigationMessage = "Add at least one waypoint first"; return }
        var route = navigationWaypoints.map(function(point) { return {x:point.x, y:point.y, yaw:point.yaw} })
        navigationMessage = "Starting route through " + route.length + " waypoint(s)…"
        request("/api/navigation/waypoints", "POST", {waypoints:route}, function(data, error) {
            navigationMessage = error ? ("Route failed · " + error) : ("Waypoint route active · " + ((data || {}).count || route.length) + " stops")
        })
    }
    function runSelectedTarget() {
        if (navigationGoalMarker.x === undefined) { navigationMessage = "Select or place a target first"; return }
        navigationMessage = "Sending selected target…"
        request("/api/navigation/goal", "POST", {x:navigationGoalMarker.x, y:navigationGoalMarker.y, yaw:navigationGoalMarker.yaw}, function(_, error) {
            navigationMessage = error ? ("Target failed · " + error) : "Target sent · robot navigating"
        })
    }
    function cancelNavigation() {
        request("/api/navigation/cancel", "POST", {}, function(_, error) {
            navigationMessage = error ? ("Cancel failed · " + error) : "Goal cancelled · motion zeroed"
        })
    }
    function refreshNavigationLibrary() {
        request("/api/navigation/library", "GET", undefined, function(data, error) {
            if (!error) {
                navigationLibrary = (data || {}).items || []
                navigationMapId = String((data || {}).map_id || "")
            }
        })
    }
    function saveNavigationItem(kind, name, role, atRobot) {
        var body = {kind:kind, name:name, role:role || "place"}
        if (kind !== "target") body.waypoints = navigationWaypoints
        else if (atRobot) {
            // The dock pose is most accurate when read off the robot while it
            // is physically sitting in the dock.
            var pose = value("telemetry.map_pose", ({}))
            if (!pose.available) {
                navigationMessage = "Robot position unknown · localize before capturing the dock"
                return
            }
            body.pose = {x:pose.x, y:pose.y, yaw:pose.yaw}
        } else body.pose = navigationGoalMarker
        request("/api/navigation/library/save", "POST", body, function(data, error) {
            navigationMessage = error
                ? ("Save failed · " + error)
                : ((body.role === "dock" ? "Dock set · " : "Saved " + kind + " · ") + name)
            if (!error) navigationLibrary = (data || {}).items || []
        })
    }
    function loadNavigationItem(index) {
        var item = navigationLibrary[index]
        if (!item) return
        if (item.map_id && navigationMapId && item.map_id !== navigationMapId) {
            navigationMessage = "This item belongs to a different saved map"
            return
        }
        var points = (item.points || []).map(function(point) { return navigationDisplayPoint(point) })
        if (item.kind === "target") {
            navigationGoalMarker = points[0] || ({})
            navigationPlacement = "goal"
        } else {
            navigationWaypoints = points
            navigationPlacement = "waypoint"
        }
        navigationMessage = "Loaded " + item.kind + " · " + item.name
    }
    function deleteNavigationItem(index) {
        var item = navigationLibrary[index]
        if (!item) return
        request("/api/navigation/library/delete", "POST", {name:item.name, kind:item.kind}, function(data, error) {
            navigationMessage = error ? ("Delete failed · " + error) : ("Deleted · " + item.name)
            if (!error) navigationLibrary = (data || {}).items || []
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
    function serviceActive(id) {
        var service = serviceById(id)
        return service && ["running", "external", "degraded"].includes(service.state)
    }
    function mappingActionReady(id) {
        if (id === "save_pose_graph") return serviceActive("slam_toolbox") || serviceActive("explore")
        if (id === "save_pbstream") return serviceActive("cartographer")
        if (id === "save_map") return serviceActive("gmapping") || serviceActive("cartographer") || serviceActive("slam_toolbox") || serviceActive("rtabmap") || serviceActive("explore")
        return true
    }
    function openMode(title, ids) {
        selectedModeTitle = title
        selectedModeIds = ids
        if (title === "NAVIGATION") refreshNavigationLibrary()
        if (title === "NAVIGATION") refreshDockStatus()
        if (title === "NAVIGATION" || title === "MAPPING" || title === "EXPLORE") refreshMapProfiles()
        modeDetail.open()
    }
    function refreshMapProfiles() {
        request("/api/map/profiles", "GET", undefined, function(data, error) {
            if (!error) mapProfiles = data || ({})
        })
    }
    function refreshDockStatus() {
        request("/api/dock", "GET", undefined, function(data, error) {
            if (!error) dockStatus = data || ({})
        })
    }
    function dockRobot(action) {
        request("/api/navigation/" + action, "POST", {}, function(_, error) {
            navigationMessage = error
                ? ((action === "dock" ? "Dock" : "Undock") + " failed · " + error)
                : (action === "dock" ? "Returning to the dock" : "Leaving the dock")
            refreshDockStatus()
        })
    }
    function mapProfileAction(command, body, describe) {
        mapProfileBusy = true
        request("/api/map/profiles/" + command, "POST", body, function(data, error) {
            mapProfileBusy = false
            mapProfileMessage = error ? (describe + " failed · " + error) : (describe + " · done")
            if (error) { refreshMapProfiles(); return }
            mapProfiles = (data || {}).profiles || ({})
            // Markers are keyed by map, so the library follows the live map.
            refreshNavigationLibrary()
        })
    }
    function captureMapProfile(name, id) {
        mapProfileAction("capture", {name: name, id: id}, id ? "Update map" : "Save map")
    }
    function activateMapProfile(id) {
        mapProfileAction("activate", {id: id}, "Load map")
    }
    function setDefaultMapProfile(id) {
        mapProfileAction("default", {id: id}, "Set default map")
    }
    function deleteMapProfile(id) {
        if (mapProfileConfirmId !== id) {
            mapProfileConfirmId = id
            mapProfileMessage = "Press DELETE again to forget this map and its markers"
            return
        }
        mapProfileConfirmId = ""
        mapProfileAction("delete", {id: id}, "Delete map")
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
        // Start in the same GPU-rendered Eyes mode used by the F1/Eyes
        // control. The API call is idempotent when the overlay is already up.
        openShaderEyes()
        refresh()
        // Load the service model eagerly. This keeps Services drawable when it
        // is selected during kiosk startup as well as after normal navigation.
        refreshServices()
        fetchStandbyConfig()
    }
    Timer { interval: 2000; running: true; repeat: true; onTriggered: app.refresh() }
    Timer { interval: 150; running: true; repeat: true; onTriggered: app.refreshVoice() }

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
        // Eyes are deliberately plain here: CRT raster, scanlines and glow
        // are applied as one display-wide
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
                    EyesFace {
                        anchors.fill: parent
                        mood: (app.eyesSleeping || app.standingBy) ? "sleeping" : app.eyeMood
                        voiceState: app.voiceState
                        whisperMode: app.whisperMode
                        activity: app.voiceActivity
                        turnRate: Number(app.value("telemetry.motion.angular_dps", 0))
                        performanceMode: false
                        onMouthPinched: app.request("/api/mouth/pinch", "POST", {}, function() {})
                        onMouthLongPressed: app.toggleWhisperMode()
                    }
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
                    // A subtle status line while the standby-restored services
                    // relaunch; the eyes themselves already opened on wake.
                    Row {
                        visible: app.wakingUp
                        anchors.bottom: parent.bottom; anchors.bottomMargin: screen.height * .06
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 8
                        BusyIndicator { width: 20; height: 20; running: app.wakingUp; palette.highlight: "#b9eaff" }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: "WAKING UP…"; color: "#b9eaff"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1 }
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
                onReleased: { app.eyesButtonPressed = false; app.toggleEyesSleep(); if (!app.eyesSleeping) app.refresh() }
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
            standardStartBusy: app.standardStartBusy
            standardBusyAction: app.standardBusyAction
            pendingServiceId: app.pendingServiceId
            pendingServiceAction: app.pendingServiceAction
            standingBy: app.standingBy
            standbyActionBusy: app.standbyActionBusy
            onOpenService: app.openService(service)
            onOpenMode: app.openMode(title, serviceIds)
            onServiceAction: app.serviceAction(serviceId, action)
            onStartStandard: app.startStandard()
            onRestartStandard: app.standardStackAction("restart")
            onStopStack: app.standardStackAction("stop")
            onOpenLights: { lightDialog.selectedPreset = app.lightPreset; lightDialog.brightness = app.lightBrightness; lightDialog.open() }
            onRebootMinimalOnce: app.rebootMinimalOnce()
            onEnterStandby: app.enterStandby()
            onWakeFromStandby: app.wakeFromStandby()
            onOpenStandbySettings: { standbyDialog.idleMinutes = app.standbyIdleMinutes; standbyDialog.open() }
        }
    }
    // Topmost, invisible: records any touch as activity and, while asleep,
    // wakes immediately - then declines the event so the real control
    // underneath (a button, a map drag, etc.) still receives it normally.
    MouseArea {
        anchors.fill: parent
        z: 999
        propagateComposedEvents: true
        onPressed: { app.registerTouchActivity(); mouse.accepted = false }
    }
    LightDialog {
        id: lightDialog
        selectedPreset: app.lightPreset
        brightness: app.lightBrightness
        onApplyPreset: app.setLightPreset(preset, brightness)
    }
    StandbyDialog {
        id: standbyDialog
        idleMinutes: app.standbyIdleMinutes
        onApplyIdleMinutes: app.setStandbyIdleMinutes(minutes)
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
        modal: true; focus: true; closePolicy: Popup.CloseOnEscape
        width: Math.min(app.width - 48, 1840); height: Math.min(app.height - 48, 1000)
        anchors.centerIn: Overlay.overlay
        padding: 22
        background: Rectangle { color: "#071827"; border.color: "#2b79a8"; border.width: 2; radius: 18 }
        header: Rectangle { height: 82; color: "#0a2032"; radius: 18
            RowLayout { anchors.fill: parent; anchors.leftMargin: 26; anchors.rightMargin: 18
                Column { Layout.fillWidth: true
                    Label { text: app.selectedModeTitle + " OPTIONS"; color: "#e0f4ff"; font.pixelSize: 27; font.bold: true }
                    Label { text: app.selectedModeTitle === "MAPPING" ? "Start one mapper, drive the robot, then save the live map" : app.selectedModeTitle === "EXPLORE" ? "Autonomously maps the house · Nav2 avoids obstacles with lidar + depth camera · stops itself when fully explored · save or stop anytime" : "Localize first · then choose ONE target or build a MULTI-STOP route · drag on the map to set heading"; color: "#83abc3"; font.pixelSize: 13 }
                    Label { visible: text.length > 0; text: app.notice; color: app.cyan; font.pixelSize: 12; font.bold: true }
                }
                Button { text: "×"; width: 54; height: 50; onClicked: modeDetail.close()
                    contentItem: Label { text: parent.text; color: "#b7d9ef"; font.pixelSize: 30; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { color: "#102d42"; border.color: "#377397"; radius: 10 }
                }
            }
        }
        contentItem: RowLayout { spacing: 14
            MapView {
                visible: app.selectedModeTitle === "MAPPING" || app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"
                Layout.preferredWidth: app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE" ? 1080 : 700; Layout.fillHeight: true
                map: app.value("telemetry.map", ({})); accent: app.mint
                saving: app.mapSaveBusy; saveSucceeded: app.mapSaveSucceeded; saveMessage: app.mapSaveMessage
                navigationMode: app.selectedModeTitle === "NAVIGATION"; placementMode: app.navigationPlacement; navigationMessage: app.navigationMessage
                showRobotPose: app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"
                showProjectedPaths: app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"
                showExploreOverlay: app.selectedModeTitle === "EXPLORE"
                frontiers: app.value("telemetry.map.frontiers", [])
                waypoints: app.navigationWaypoints; startMarker: app.navigationStartMarker; goalMarker: app.navigationGoalMarker
                robotPose: app.value("telemetry.map_pose", ({})); navigationPath: app.value("telemetry.navigation_path", ({})); navigationLocalPath: app.value("telemetry.navigation_local_path", ({})); navigationState: app.value("telemetry.navigation", ({}))
                localization: app.value("telemetry.localization", ({}))
                dockStatus: app.dockStatus
                savedItems: app.navigationLibrary
                onPlacementModeRequested: app.navigationPlacement = mode
                onMapPoseSelected: app.sendNavigationPoint(normalizedX, normalizedY, headingX, headingY)
                onUndoWaypointRequested: app.undoWaypoint()
                onClearWaypointsRequested: app.clearWaypoints()
                onRunWaypointsRequested: app.runWaypoints()
                onRunTargetRequested: app.runSelectedTarget()
                onCancelRequested: app.cancelNavigation()
                onDockRequested: app.dockRobot("dock")
                onUndockRequested: app.dockRobot("undock")
                onSaveRequested: app.saveNavigationItem(kind, name, role, atRobot)
                onLoadRequested: app.loadNavigationItem(index)
                onDeleteRequested: app.deleteNavigationItem(index)
            }
            ColumnLayout { Layout.fillWidth: true; Layout.fillHeight: true; spacing: 12
                MapProfilePanel {
                    visible: app.selectedModeTitle === "MAPPING" || app.selectedModeTitle === "NAVIGATION" || app.selectedModeTitle === "EXPLORE"
                    Layout.fillWidth: true; Layout.preferredHeight: visible ? 210 : 0
                    profiles: app.mapProfiles; accent: app.mint
                    busy: app.mapProfileBusy; message: app.mapProfileMessage
                    onCaptureRequested: app.captureMapProfile(name, id)
                    onActivateRequested: app.activateMapProfile(id)
                    onDefaultRequested: app.setDefaultMapProfile(id)
                    onDeleteRequested: app.deleteMapProfile(id)
                }
                Rectangle {
                    id: exploreCamera
                    visible: app.selectedModeTitle === "EXPLORE"
                    Layout.fillWidth: true; Layout.preferredHeight: visible ? 390 : 0
                    color: "#04101a"; border.color: camera.available ? app.cyan : "#23465a"; radius: 10; clip: true
                    property var camera: app.value("telemetry.camera", ({}))
                    property int refreshNonce: 0
                    Timer { interval: 500; running: exploreCamera.visible; repeat: true; onTriggered: exploreCamera.refreshNonce += 1 }
                    Text { x: 14; y: 12; text: "LIVE CAMERA"; color: exploreCamera.camera.available ? app.cyan : "#7899ae"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1.2 }
                    Text { anchors.right: parent.right; anchors.rightMargin: 14; y: 13; text: exploreCamera.camera.available ? "● ORBBEC RGB" : "○ WAITING FOR CAMERA"; color: exploreCamera.camera.available ? app.cyan : "#f0ae36"; font.pixelSize: 10; font.bold: true }
                    Rectangle {
                        x: 14; y: 42; width: parent.width - 28; height: parent.height - 56
                        color: "#071925"; border.color: "#173d52"; radius: 7; clip: true
                        Image {
                            anchors.fill: parent
                            source: exploreCamera.camera.available ? "http://127.0.0.1:8765/api/camera.jpg?v=" + String(exploreCamera.refreshNonce) : ""
                            cache: false; asynchronous: true; fillMode: Image.PreserveAspectFit; smooth: true
                        }
                        Text { anchors.centerIn: parent; visible: !exploreCamera.camera.available; text: "Waiting for /camera/color/image_raw/compressed"; color: "#718fa2"; font.pixelSize: 12 }
                    }
                }
                Rectangle {
                    id: exploreStatus
                    visible: app.selectedModeTitle === "EXPLORE"
                    Layout.fillWidth: true; Layout.preferredHeight: visible ? 100 : 0
                    color: "#071925"; border.color: exploration.available ? app.mint : "#405464"; radius: 8
                    property var exploration: app.value("telemetry.explore", ({}))
                    property var exploreService: app.serviceById("explore") || ({})
                    property var resume: exploreService.resume || ({})
                    property string resumeMode: resume.available ? "saved_pose" : (resume.legacy_available ? "original_start" : "")
                    RowLayout { anchors.fill: parent; anchors.margins: 12; spacing: 14
                        Column { Layout.fillWidth: true; spacing: 6
                            Text { text: String(exploreStatus.exploration.state || "STOPPED").replace(/_/g, " "); color: exploreStatus.exploration.available ? app.mint : "#7899ae"; font.pixelSize: 14; font.bold: true }
                            Text { width: parent.width; text: exploreStatus.exploration.reason || "Exploration status unavailable"; color: "#a7c5d7"; font.pixelSize: 11; elide: Text.ElideRight }
                        }
                        Column { spacing: 5
                            Text { text: "AREA  " + Number(exploreStatus.exploration.mapped_free_area_m2 || 0).toFixed(1) + " m²"; color: "#d8effb"; font.pixelSize: 11; font.bold: true }
                            Text { text: "GOALS  " + String(exploreStatus.exploration.goals_reached || 0); color: "#d8effb"; font.pixelSize: 11; font.bold: true }
                            Text { text: "FRONTIERS  " + String(exploreStatus.exploration.meaningful_frontiers || 0); color: "#d8effb"; font.pixelSize: 11; font.bold: true }
                        }
                        Button { visible: app.serviceActive("explore"); Layout.preferredWidth: 126; Layout.preferredHeight: 44; enabled: !app.mapSaveBusy; text: app.mapSaveBusy ? "SAVING…" : "■ SAVE & STOP"; onClicked: app.saveAndStopExplore()
                            contentItem: Text { text: parent.text; color: parent.enabled ? "#d8f4e6" : "#607786"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 6; color: "#10402f"; border.color: parent.enabled ? app.mint : "#405464" }
                        }
                        Button { visible: !app.serviceActive("explore"); Layout.preferredWidth: 156; Layout.preferredHeight: 44; enabled: exploreStatus.resumeMode.length > 0 && app.pendingServiceId.length === 0
                            text: app.resumeConfirmMode === exploreStatus.resumeMode ? "CONFIRM RESUME" : exploreStatus.resume.available ? "▶ RESUME SAVED" : exploreStatus.resume.legacy_available ? "▶ RESUME AT START" : "NO CHECKPOINT"
                            onClicked: app.resumeExplore(exploreStatus.resumeMode)
                            contentItem: Text { text: parent.text; color: parent.enabled ? "#d8effb" : "#607786"; font.pixelSize: 9; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 6; color: "#0b3145"; border.color: parent.enabled ? app.cyan : "#405464" }
                        }
                    }
                }
                GridLayout { Layout.fillWidth: true; Layout.fillHeight: true; columns: 2; columnSpacing: 12; rowSpacing: 12
                    Repeater { model: app.selectedModeServices
                        delegate: Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 104; radius: 10; color: "#091d2e"; border.color: app.serviceColor(modelData.state)
                        MouseArea { anchors.left: parent.left; anchors.top: parent.top; anchors.bottom: parent.bottom; anchors.right: actionButton.left; z: 0; cursorShape: Qt.PointingHandCursor; onClicked: { modeDetail.close(); app.openService(modelData) } }
                        Column { anchors.left: parent.left; anchors.right: actionButton.left; anchors.leftMargin: 14; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter; spacing: 7
                            Text { text: modelData.name; color: "#def2ff"; font.pixelSize: 14; font.bold: true; width: parent.width; elide: Text.ElideRight }
                            Text { text: modelData.description || modelData.diagnosis || ""; color: "#7fa4b9"; font.pixelSize: 10; width: parent.width; elide: Text.ElideRight }
                            Text { text: String(modelData.state).toUpperCase() + "  ·  " + (modelData.diagnosis || ""); color: app.serviceColor(modelData.state); font.pixelSize: 9; font.bold: true; width: parent.width; elide: Text.ElideRight }
                        }
                        Button { id: actionButton; z: 1; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter; width: 92; height: 46
                            property bool mappingReady: modelData.group !== "mapping_action" || app.mappingActionReady(modelData.id)
                            property bool actionBusy: app.pendingServiceId === modelData.id
                            enabled: mappingReady && !actionBusy && !(modelData.id === "save_map" && app.mapSaveBusy) && !["starting", "stopping", "unavailable"].includes(modelData.state)
                            property bool canStart: modelData.state === "stopped" || modelData.state === "failed"
                            text: actionBusy ? (app.pendingServiceAction === "start" ? "STARTING…" : app.pendingServiceAction === "stop" ? "STOPPING…" : "WORKING…") : modelData.id === "save_map" && app.mapSaveBusy ? "SAVING…" : (modelData.group === "mapping_action" ? (mappingReady ? "▶ SAVE" : "WAIT") : (canStart ? "▶ START" : "■ STOP"))
                            scale: down ? 0.95 : 1.0
                            Behavior on scale { NumberAnimation { duration: 70 } }
                            onClicked: {
                                if (modelData.id === "save_map") app.saveMap()
                                else app.serviceAction(modelData.id, canStart ? "start" : "stop")
                            }
                            contentItem: Text { text: parent.text; color: parent.enabled ? app.serviceColor(modelData.state) : "#607786"; font.pixelSize: 10; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                            background: Rectangle { radius: 8; color: actionButton.actionBusy || actionButton.down ? "#087fca" : "#0a2335"; border.width: actionButton.actionBusy ? 2 : 1; border.color: actionButton.actionBusy ? "#b9eaff" : (parent.enabled ? app.serviceColor(modelData.state) : "#405464")
                                SequentialAnimation on opacity { running: actionButton.actionBusy; loops: Animation.Infinite; NumberAnimation { to: 0.72; duration: 420 } NumberAnimation { to: 1; duration: 420 } }
                            }
                        }
                    }
                }
            }
        }
        }
        Timer {
            interval: 4000
            running: modeDetail.visible && app.selectedModeTitle === "NAVIGATION"
            repeat: true
            onTriggered: app.refreshDockStatus()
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
