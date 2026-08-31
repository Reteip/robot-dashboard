import QtQuick 2.15
import QtQuick.Controls 2.15

// Named house maps. Capturing the live map into a profile is what gives
// markers a stable home: the profile ID never changes when the map is
// refined, so places and the dock survive every later save.
Rectangle {
    id: root
    property var profiles: ({})
    property color accent: "#57db8e"
    property string message: ""
    property bool busy: false
    signal captureRequested(string name, string id)
    signal activateRequested(string id)
    signal defaultRequested(string id)
    signal deleteRequested(string id)

    readonly property var items: (profiles.profiles || [])
    readonly property var selected: items[Math.max(0, Math.min(profileCombo.currentIndex, items.length - 1))] || ({})
    readonly property var heldBy: (profiles.held_by || [])
    readonly property bool locked: heldBy.length > 0
    readonly property bool unsaved: !!profiles.live_saved && !profiles.active

    color: "#071925"; border.color: "#1d4a67"; radius: 10

    Column {
        anchors.fill: parent; anchors.margins: 12; spacing: 8

        Row {
            width: parent.width; spacing: 8
            Text { text: "HOUSE MAPS"; color: root.accent; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1.2 }
            Text {
                text: root.profiles.active ? "· ACTIVE " + root.selectedName(root.profiles.active) : root.unsaved ? "· LIVE MAP NOT SAVED" : "· NO MAP"
                color: root.profiles.active ? "#d8effb" : "#f0ae36"; font.pixelSize: 11; font.bold: true
            }
        }
        Text {
            width: parent.width; wrapMode: Text.WordWrap; font.pixelSize: 9
            color: root.locked ? "#f0ae36" : "#8fb1c4"
            text: root.locked
                ? "Loading and deleting are blocked while " + root.heldBy.join(", ") + " holds the live map. Stop mapping and navigation first."
                : root.unsaved
                    ? "The live map belongs to no profile yet. Save it as a map so markers stay attached when you map again."
                    : "Update re-captures the live map into the selected profile and keeps every marker attached to it."
        }

        Row {
            width: parent.width; spacing: 6
            ComboBox {
                id: profileCombo
                width: parent.width - 132; height: 34
                model: root.items.map(function(profile) {
                    return profile.name
                        + (profile.default ? "  ★ DEFAULT" : "")
                        + (profile.active ? "  ● LIVE" : "")
                        + (profile.navigable ? "" : "  (no raster)")
                })
                displayText: count ? currentText : "No saved house maps"
                contentItem: Text { leftPadding: 10; text: profileCombo.displayText; color: "#a7c7d8"; font.pixelSize: 10; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                background: Rectangle { radius: 6; color: "#061a28"; border.color: "#28617e" }
            }
            Rectangle {
                width: 126; height: 34; radius: 6; color: "#0a2536"
                border.color: root.canUpdate ? root.accent : "#405464"
                opacity: root.canUpdate ? 1 : .45
                Text { anchors.centerIn: parent; text: root.busy ? "SAVING…" : "↻ UPDATE MAP"; color: root.canUpdate ? "#d8f4e6" : "#607786"; font.pixelSize: 9; font.bold: true }
                MouseArea {
                    anchors.fill: parent; enabled: root.canUpdate; cursorShape: Qt.PointingHandCursor
                    onClicked: root.captureRequested("", String(root.selected.id || ""))
                }
            }
        }

        Row {
            width: parent.width; spacing: 6
            Repeater {
                model: [
                    ["load", "▶ LOAD", "#24b8ff", "#0b3145"],
                    ["default", "★ SET DEFAULT", "#57db8e", "#10402f"],
                    ["delete", "DELETE", "#a34553", "#321921"]
                ]
                delegate: Rectangle {
                    id: profileAction
                    width: modelData[0] === "default" ? (parent.width - 12) * 0.4 : (parent.width - 12) * 0.3
                    height: 34; radius: 6; color: modelData[3]
                    property bool ready: root.items.length > 0 && !root.busy
                        && (modelData[0] === "default" || !root.locked)
                        && !(modelData[0] === "load" && (root.selected.active || !root.selected.navigable))
                        && !(modelData[0] === "default" && root.selected.default)
                    border.color: profileAction.ready ? modelData[2] : "#405464"
                    opacity: profileAction.ready ? 1 : .45
                    Text { anchors.centerIn: parent; text: modelData[1]; color: profileAction.ready ? modelData[2] : "#607786"; font.pixelSize: 9; font.bold: true }
                    MouseArea {
                        anchors.fill: parent; enabled: profileAction.ready; cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var id = String(root.selected.id || "")
                            if (modelData[0] === "load") root.activateRequested(id)
                            else if (modelData[0] === "default") root.defaultRequested(id)
                            else root.deleteRequested(id)
                        }
                    }
                }
            }
        }

        Row {
            width: parent.width; spacing: 6
            TextField {
                id: newName
                width: parent.width - 132; height: 34; placeholderText: "New house map name"
                color: "#d9effc"; font.pixelSize: 10; selectByMouse: true
                background: Rectangle { radius: 6; color: "#061a28"; border.color: "#28617e" }
            }
            Rectangle {
                id: saveAsNew
                width: 126; height: 34; radius: 6; color: "#0a2536"
                property bool ready: newName.text.trim().length > 0 && !!root.profiles.live_saved && !root.busy
                border.color: saveAsNew.ready ? "#24b8ff" : "#405464"
                opacity: saveAsNew.ready ? 1 : .45
                Text { anchors.centerIn: parent; text: "+ SAVE AS NEW"; color: saveAsNew.ready ? "#d8effb" : "#607786"; font.pixelSize: 9; font.bold: true }
                MouseArea {
                    anchors.fill: parent; enabled: saveAsNew.ready; cursorShape: Qt.PointingHandCursor
                    onClicked: { root.captureRequested(newName.text.trim(), ""); newName.text = "" }
                }
            }
        }

        Text {
            width: parent.width; visible: root.message.length > 0; text: root.message
            color: root.accent; font.pixelSize: 10; font.bold: true; wrapMode: Text.WordWrap
        }
    }

    readonly property bool canUpdate: !!profiles.live_saved && items.length > 0 && !busy && !!selected.id

    function selectedName(id) {
        for (var i = 0; i < items.length; ++i) if (items[i].id === id) return items[i].name
        return id
    }
}
