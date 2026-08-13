import QtQuick 2.15

Rectangle {
    id: panel
    property color accent: "#24b8ff"
    property string title: "PANEL"
    property string tag: ""
    default property alias content: body.data

    radius: 15
    border.width: 1
    border.color: "#1a4762"
    gradient: Gradient {
        GradientStop { position: 0.0; color: "#0b2234" }
        GradientStop { position: 0.46; color: "#081a2a" }
        GradientStop { position: 1.0; color: "#061522" }
    }
    clip: true

    // Static layers create depth without an animation or a shader pass.
    Rectangle { x: 0; y: 16; width: 2; height: parent.height - 32; color: panel.accent; opacity: .72 }
    Rectangle { anchors.top: parent.top; anchors.right: parent.right; width: parent.width * .42; height: 1; color: "#b3e9ff"; opacity: .08 }
    Rectangle { anchors.right: parent.right; anchors.bottom: parent.bottom; width: 38; height: 38; rotation: 45; color: "#0e3851"; opacity: .33; transformOrigin: Item.Center }
    Row {
        id: heading
        x: 18; y: 16; width: parent.width - 36; height: 20; spacing: 8
        Text { id: titleText; text: panel.title; color: "#b9d7e9"; font.pixelSize: 13; font.bold: true; font.letterSpacing: 1.8 }
        Item { width: Math.max(0, parent.width - titleText.width - tagText.width - 12); height: 1 }
        Text { id: tagText; text: panel.tag; color: panel.accent; font.pixelSize: 11; font.bold: true; font.letterSpacing: 1.3; anchors.verticalCenter: parent.verticalCenter }
    }
    Item { id: body; x: 18; y: 48; width: parent.width - 36; height: parent.height - 64 }
}
