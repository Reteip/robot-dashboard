import QtQuick 2.15

Item {
    id: twin
    property var jointValues: []
    property var endEffector: ({})
    property var motion: ({})
    property color cyan: "#26baff"
    property color mint: "#57db8e"
    property real bodyWidth: Math.min(width * .58, height * .88)
    property real bodyX: width * .18
    property real bodyY: height - bodyWidth * .80 - 10
    property real pixelsPerMeter: bodyWidth * 2.15
    property real baseX: bodyX + bodyWidth * .335
    property real baseY: bodyY + bodyWidth * .15
    property real j1: jointDegrees("arm1_Joint", 0, 90)
    property real j2: jointDegrees("arm2_Joint", 1, 135)
    property real j3: jointDegrees("arm3_Joint", 2, 12)
    property real j4: jointDegrees("arm4_Joint", 3, 20)
    property real j5: jointDegrees("arm5_Joint", 4, 90)
    property real gripper: jointDegrees("rlink1_Joint", 5, 0)
    property bool moving: Math.abs(Number(motion.linear_mps || 0)) > .015 || Math.abs(Number(motion.angular_dps || 0)) > 1
    property real wheelPhase: 0

    function jointDegrees(name, fallbackIndex, fallback) {
        if (!jointValues) return fallback
        for (var i = 0; i < jointValues.length; ++i) {
            var value = jointValues[i]
            if (value && value.name === name && isFinite(Number(value.degrees))) return Number(value.degrees)
        }
        var indexed = jointValues[fallbackIndex]
        return indexed && isFinite(Number(indexed.degrees)) ? Number(indexed.degrees) : fallback
    }
    function px(meters) { return meters * pixelsPerMeter }
    function hasEndEffector() { return !!(endEffector && endEffector.available && endEffector.position_m && endEffector.position_m.length === 3) }

    Rectangle { anchors.fill: parent; color: "#071721"; border.color: "#1d5068"; radius: 5 }
    Image { x: twin.bodyX; y: twin.bodyY; width: twin.bodyWidth; height: twin.bodyWidth * .80; source: "../assets/m3pro-profile/m3pro-chassis-photo-alpha.png"; fillMode: Image.Stretch; smooth: true; mipmap: true }

    Repeater {
        model: [Qt.point(.14, .77), Qt.point(.66, .77)]
        delegate: Item {
            x: twin.bodyX + twin.bodyWidth * modelData.x - twin.bodyWidth * .105; y: twin.bodyY + twin.bodyWidth * modelData.y - twin.bodyWidth * .105
            width: twin.bodyWidth * .21; height: width; rotation: twin.wheelPhase; visible: twin.moving; opacity: .58
            Rectangle { anchors.fill: parent; radius: width / 2; color: "transparent"; border.color: twin.cyan; border.width: 1 }
            Repeater { model: 8; delegate: Rectangle { width: parent.width * .025; height: parent.height * .17; radius: width; color: twin.cyan; x: parent.width / 2 - width / 2; y: parent.height * .02; transform: Rotation { origin.x: width / 2; origin.y: parent.height / 2 - y; angle: index * 45 } } }
        }
    }
    RotationAnimation on wheelPhase { running: twin.moving; from: 0; to: 360; duration: 900; loops: Animation.Infinite }

    // Each moving section is a child of its physical parent pivot. This keeps
    // the product-style arm visibly connected for every telemetry pose.
    Item {
        id: armMount
        x: twin.baseX; y: twin.baseY
        Rectangle { x: -twin.px(.020); y: -twin.px(.020); width: twin.px(.040); height: twin.px(.040); radius: width / 2; color: "#242d31"; border.color: twin.cyan; border.width: 1 }
        Text { x: twin.px(.024); y: -twin.px(.044); text: "J1 " + Math.round(twin.j1) + "°"; color: twin.cyan; font.pixelSize: 8; font.bold: true }
        M3ArmLink { length: twin.px(.055); linkWidth: twin.px(.034); railColor: "#c7c2bb" }
        Item {
            // J2 reads 90° when the link stands fully vertical; higher values lean it back.
            y: -twin.px(.055); rotation: twin.j2 - 90
            Behavior on rotation { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
            M3ArmLink { length: twin.px(.090); linkWidth: twin.px(.040) }
            Item {
                // J3 also reads 90° when straight in line with the upper arm; lower values fold the elbow forward.
                y: -twin.px(.090); rotation: twin.j3 - 90
                Behavior on rotation { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                M3ArmLink { length: twin.px(.090); linkWidth: twin.px(.037) }
                Item {
                    // Same 90 deg-straight convention as J2/J3: higher values fold the wrist forward.
                    y: -twin.px(.090); rotation: twin.j4 - 90
                    Behavior on rotation { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                    M3ArmLink { length: twin.px(.073); linkWidth: twin.px(.034) }
                    Rectangle { x: -twin.px(.040); y: -twin.px(.065); width: twin.px(.080); height: twin.px(.031); radius: twin.px(.008); color: "#171d20"; border.color: "#778386"; border.width: 1 }
                    Item {
                        y: -twin.px(.073); rotation: twin.j5 - 90
                        Behavior on rotation { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                        Rectangle { x: -twin.px(.030); y: -twin.px(.048); width: twin.px(.060); height: twin.px(.050); radius: twin.px(.007); color: "#20282c"; border.color: "#d8ddd9"; border.width: 1 }
                        Item {
                            y: -twin.px(.044); rotation: -8
                            property real opening: Math.max(twin.px(.012), Math.min(twin.px(.030), twin.px(.014) + Math.abs(twin.gripper) * twin.px(.0018)))
                            Rectangle { x: -twin.px(.034); y: -twin.px(.012); width: twin.px(.068); height: twin.px(.024); radius: twin.px(.005); color: "#161d21"; border.color: "#ccd4d2"; border.width: 1 }
                            Rectangle { x: -opening - twin.px(.018); y: -twin.px(.087); width: twin.px(.014); height: twin.px(.080); radius: twin.px(.004); color: "#11171b"; border.color: "#dce1de"; border.width: 1 }
                            Rectangle { x: opening + twin.px(.004); y: -twin.px(.087); width: twin.px(.014); height: twin.px(.080); radius: twin.px(.004); color: "#11171b"; border.color: "#dce1de"; border.width: 1 }
                            Rectangle { x: -opening - twin.px(.018); y: -twin.px(.091); width: twin.px(.042); height: twin.px(.013); radius: twin.px(.003); color: "#141a1e"; border.color: "#dce1de"; border.width: 1 }
                            Rectangle { x: opening - twin.px(.024); y: -twin.px(.091); width: twin.px(.042); height: twin.px(.013); radius: twin.px(.003); color: "#141a1e"; border.color: "#dce1de"; border.width: 1 }
                            Rectangle { visible: twin.hasEndEffector(); x: -5; y: -twin.px(.105) - 5; width: 10; height: 10; radius: 5; color: twin.mint; border.color: "#d8ffe9"; border.width: 1 }
                        }
                    }
                }
            }
        }
    }
    Text { anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 8; text: moving ? "LIVE DRIVE + ARM PROFILE" : "LEFT PROFILE · LIVE JOINT FEEDBACK"; color: moving ? mint : "#6f95aa"; font.pixelSize: 9; font.bold: true; font.letterSpacing: 1.1 }
}
