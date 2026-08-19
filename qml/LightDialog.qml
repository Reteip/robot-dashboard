import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Dialog {
    id: root
    modal: true
    focus: true
    width: 900
    height: 650
    anchors.centerIn: Overlay.overlay
    property string selectedPreset: "auto"
    property int brightness: 100
    property string message: "Auto lets voice interactions control the strip"
    signal applyPreset(string preset, int brightness)

    background: Rectangle { color: "#071827"; border.color: "#2b79a8"; border.width: 2; radius: 18 }
    header: Rectangle { height: 82; color: "#0a2032"; radius: 18
        RowLayout { anchors.fill: parent; anchors.leftMargin: 24; anchors.rightMargin: 18
            ColumnLayout { Layout.fillWidth: true; spacing: 3
                Text { text: "RGB LIGHT STRIP"; color: "#e0f4ff"; font.pixelSize: 27; font.bold: true }
                Text { text: root.message; color: "#83abc3"; font.pixelSize: 12 }
            }
            Button { text: "×"; Layout.preferredWidth: 58; Layout.preferredHeight: 50; onClicked: root.close()
                contentItem: Text { text: parent.text; color: "#b7d9ef"; font.pixelSize: 30; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { color: "#102d42"; border.color: "#377397"; radius: 10 }
            }
        }
    }
    contentItem: ColumnLayout { spacing: 18
        GridLayout { Layout.fillWidth: true; Layout.fillHeight: true; columns: 4; columnSpacing: 12; rowSpacing: 12
            Repeater { model: [
                ["auto", "AUTO", "#142c3a"], ["off", "OFF", "#03080c"],
                ["bright-white", "BRIGHT WHITE", "#ffffff"], ["warm-white", "WARM WHITE", "#ffd09a"],
                ["reading", "READING", "#ffe1af"], ["amber", "AMBER", "#ff650d"],
                ["red", "RED", "#ff2639"], ["green", "GREEN", "#22e56a"],
                ["cyan", "CYAN", "#22c7ff"], ["blue", "BLUE", "#324fff"],
                ["flow", "BLUE FLOW", "#176ac9"]
            ]
                delegate: Button { Layout.fillWidth: true; Layout.preferredHeight: 92; checkable: true; checked: root.selectedPreset === modelData[0]
                    onClicked: { root.selectedPreset = modelData[0]; root.applyPreset(modelData[0], root.brightness) }
                    contentItem: Column { anchors.centerIn: parent; spacing: 7
                        Rectangle { width: 34; height: 20; radius: 6; anchors.horizontalCenter: parent.horizontalCenter; color: modelData[2]; border.color: modelData[0] === "off" ? "#526b79" : "#d6f2ff" }
                        Text { text: modelData[1]; color: parent.parent.checked ? "#ffffff" : "#9dc7dc"; font.pixelSize: 11; font.bold: true; anchors.horizontalCenter: parent.horizontalCenter }
                    }
                    background: Rectangle { radius: 10; color: parent.checked ? "#087fca" : "#0a2436"; border.width: parent.checked ? 2 : 1; border.color: parent.checked ? "#70d3ff" : "#285b76" }
                }
            }
        }
        RowLayout { Layout.fillWidth: true; Layout.preferredHeight: 68; spacing: 16
            Text { text: "BRIGHTNESS"; color: "#8ebbd2"; font.pixelSize: 13; font.bold: true }
            Slider { id: brightnessSlider; Layout.fillWidth: true; from: 5; to: 100; stepSize: 5; value: root.brightness
                onMoved: root.brightness = Math.round(value)
            }
            Text { text: root.brightness + "%"; color: "#e2f5ff"; font.pixelSize: 18; font.bold: true; Layout.preferredWidth: 68 }
            Button { text: "APPLY"; Layout.preferredWidth: 140; Layout.preferredHeight: 50; enabled: root.selectedPreset !== "auto" && root.selectedPreset !== "off"; onClicked: root.applyPreset(root.selectedPreset, root.brightness)
                contentItem: Text { text: parent.text; color: parent.enabled ? "#e5f8ff" : "#607786"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { radius: 9; color: parent.enabled ? "#087fca" : "#172936"; border.color: parent.enabled ? "#58c8ff" : "#405464" }
            }
        }
        Text { Layout.fillWidth: true; text: "Manual colors pause for voice listening and speech, then restore automatically."; color: "#6f99b0"; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter }
    }
}
