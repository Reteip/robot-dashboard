import QtQuick 2.15

Item {
    id: twin
    property var jointValues: []
    property var endEffector: ({})
    property var motion: ({})
    property color cyan: "#26baff"
    property color mint: "#57db8e"
    property bool moving: Math.abs(Number(motion.linear_mps || 0)) > .015 || Math.abs(Number(motion.angular_dps || 0)) > 1

    Rectangle { anchors.fill: parent; color: "#071721"; border.color: "#1d5068"; radius: 5 }
    M3ProfileTwin { anchors.fill: parent; jointValues: twin.jointValues; endEffector: twin.endEffector; motion: twin.motion; cyan: twin.cyan; mint: twin.mint }
}
