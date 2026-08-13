import QtQuick 2.15
import QtQuick.Layouts 1.15

Rectangle {
    id: root
    Layout.fillWidth: true
    Layout.fillHeight: true
    property string title: "METRIC"
    property string main: "—"
    property string sub: ""
    property color accent: "#24b8ff"
    property var historySamples: []
    property string historyField: ""
    color: "#091d2e"
    border.color: "#1b4b67"
    radius: 16
    Column {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 8
        Text { text: title; color: "#86aabe"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 2 }
        HistoryChart {
            width: parent.width; height: historyField.length ? 92 : 0
            visible: historyField.length > 0
            samples: historySamples; field: historyField; accent: root.accent
        }
        Item { height: historyField.length ? 0 : 1; width: 1 }
        Text { text: main; color: "#e3f5ff"; font.pixelSize: 37; font.bold: true; elide: Text.ElideRight; width: parent.width }
        Rectangle { width: parent.width; height: 4; radius: 2; color: accent; opacity: .78 }
        Text { text: sub; color: "#7093a8"; font.pixelSize: 13; elide: Text.ElideRight; width: parent.width }
    }
}
