import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Dialog {
    id: root
    modal: true
    focus: true
    width: 720
    height: 360
    anchors.centerIn: Overlay.overlay
    property int idleMinutes: 15
    signal applyIdleMinutes(int minutes)

    background: Rectangle { color: "#071827"; border.color: "#2b79a8"; border.width: 2; radius: 18 }
    header: Rectangle { height: 82; color: "#0a2032"; radius: 18
        RowLayout { anchors.fill: parent; anchors.leftMargin: 24; anchors.rightMargin: 18
            ColumnLayout { Layout.fillWidth: true; spacing: 3
                Text { text: "STANDBY TIMEOUT"; color: "#e0f4ff"; font.pixelSize: 27; font.bold: true }
                Text { text: "How long the robot waits, untouched and silent, before it goes to standby on its own"; color: "#83abc3"; font.pixelSize: 12 }
            }
            Button { text: "×"; Layout.preferredWidth: 58; Layout.preferredHeight: 50; onClicked: root.close()
                contentItem: Text { text: parent.text; color: "#b7d9ef"; font.pixelSize: 30; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                background: Rectangle { color: "#102d42"; border.color: "#377397"; radius: 10 }
            }
        }
    }
    contentItem: ColumnLayout { spacing: 22
        RowLayout { Layout.fillWidth: true; Layout.preferredHeight: 68; spacing: 16
            Text { text: "IDLE TIMEOUT"; color: "#8ebbd2"; font.pixelSize: 13; font.bold: true }
            Slider { id: minutesSlider; Layout.fillWidth: true; from: 1; to: 60; stepSize: 1; value: root.idleMinutes
                onMoved: root.idleMinutes = Math.round(value)
            }
            Text { text: root.idleMinutes + " min"; color: "#e2f5ff"; font.pixelSize: 18; font.bold: true; Layout.preferredWidth: 84 }
        }
        Text { Layout.fillWidth: true; text: "Never triggers while the robot is actively navigating, exploring, or under manual control - only touch/voice inactivity counts."; color: "#6f99b0"; font.pixelSize: 11; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter }
        Item { Layout.fillHeight: true }
        Button { text: "APPLY"; Layout.alignment: Qt.AlignHCenter; Layout.preferredWidth: 180; Layout.preferredHeight: 50; onClicked: { root.applyIdleMinutes(root.idleMinutes); root.close() }
            contentItem: Text { text: parent.text; color: "#e5f8ff"; font.pixelSize: 12; font.bold: true; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            background: Rectangle { radius: 9; color: "#087fca"; border.color: "#58c8ff" }
        }
    }
}
