import QtQuick 2.15

/*
   Lightweight M3 Pro digital twin.

   The view follows the installed M3Pro/urdf/m3pro.urdf and the physical
   robot photographs: a broad four-wheel base with mecanum drive, forward touchscreen,
   raised arm turret and white/black servo arm. It uses only QML items;
   no STL loading, scene graph 3D, shader, or continuous redraw is needed.
*/
Item {
    id: twin
    property var jointValues: []
    property var endEffector: ({})
    property var motion: ({})
    property color cyan: "#26baff"
    property color mint: "#57db8e"
    property real drivePhase: 0
    property bool moving: Math.abs(Number(motion.linear_mps || 0)) > .015 || Math.abs(Number(motion.angular_dps || 0)) > 1
    property real j1: value(0, 90) - 90
    property real j2: value(1, 90) - 90
    property real j3: value(2, 0)
    property real j4: value(3, 0)
    property real j5: value(4, 90) - 90
    property real gripper: value(5, 0)
    property real baseYaw: Math.max(-5, Math.min(5, Number(motion.angular_dps || 0) * .06))
    property real baseShift: Math.max(-7, Math.min(7, Number(motion.linear_mps || 0) * 58))
    property real wheelTravel: 0

    function value(index, fallback) {
        var entry = jointValues && jointValues[index] ? Number(jointValues[index].degrees) : NaN
        return isFinite(entry) ? entry : fallback
    }
    function clamp(v, low, high) { return Math.max(low, Math.min(high, v)) }
    // Mecanum signs: each roller's direction follows the measured planar
    // velocity, with the two visible near-side wheels opposing correctly
    // during a turn.  The arm itself follows direct J1–J6 feedback above.
    function wheelSpeed(index) {
        var x = Number(motion.linear_x || 0), y = Number(motion.linear_y || 0)
        var turn = Number(motion.angular_dps || 0) * .012
        return index === 0 ? x + y + turn : x - y - turn
    }
    function endpointX() {
        var p = endEffector.position_m || []
        return p.length && isFinite(Number(p[0])) ? width * .52 + clamp(Number(p[0]) * width * .86, -width * .20, width * .20) : -100
    }
    function endpointY() {
        var p = endEffector.position_m || []
        return p.length > 2 && isFinite(Number(p[2])) ? height * .76 - clamp(Number(p[2]) * height * .92, -height * .08, height * .54) : -100
    }

    Timer { interval: 70; running: twin.visible && twin.moving; repeat: true; onTriggered: twin.wheelTravel += Math.max(.8, Math.abs(Number(twin.motion.linear_mps || 0)) * 14 + Math.abs(Number(twin.motion.angular_dps || 0)) * .035) }

    // Quiet engineering backdrop; it gives the panel depth without animation.
    Repeater { model: 6; Rectangle { x: index * twin.width / 5; width: 1; height: twin.height; color: "#1a4b64"; opacity: .18 } }
    Repeater { model: 4; Rectangle { y: index * twin.height / 3; width: twin.width; height: 1; color: "#1a4b64"; opacity: .18 } }

    Item {
        id: robot
        // Keep the physical vehicle broad rather than stretching with the card.
        property real visualWidth: Math.min(twin.width * .74, twin.height * 2.18)
        x: (twin.width - visualWidth) / 2 + twin.baseShift
        width: visualWidth; height: twin.height
        rotation: twin.baseYaw; transformOrigin: Item.Center
        Behavior on x { NumberAnimation { duration: 170; easing.type: Easing.OutCubic } }
        Behavior on rotation { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }

        // Broad M3 Pro chassis: layered panels give a modest three-quarter
        // depth cue while preserving a lightweight side/elevation rendering.
        Item { x: parent.width*.08; y: parent.height*.59; width: parent.width*.84; height: parent.height*.21
            Rectangle { x: parent.width*.07; y: -parent.height*.13; width: parent.width*.74; height: parent.height*.28; radius: 10; color: "#1a2d38"; border.color: "#6d8a99"; rotation: -4 }
            Rectangle { x: parent.width*.12; y: -parent.height*.07; width: parent.width*.63; height: parent.height*.18; radius: 6; color: "#0b151d"; border.color: "#487286"; rotation: -4 }
            Rectangle { anchors.fill: parent; radius: 10; color: "#101d27"; border.color: "#52788a"; border.width: 1 }
            Rectangle { x: parent.width*.05; y: parent.height*.25; width: parent.width*.88; height: parent.height*.50; radius: 6; color: "#0a151e"; border.color: "#385d70" }
            Rectangle { x: parent.width*.13; y: parent.height*.34; width: parent.width*.67; height: parent.height*.30; radius: 3; color: "#142c3a"; border.color: "#699ab0" }
            Rectangle { x: parent.width*.18; y: parent.height*.42; width: parent.width*.55; height: parent.height*.12; radius: 3; color: "#07151f"; border.color: "#2b607b" }
            Rectangle { x: parent.width*.18; y: parent.height*.77; width: parent.width*.59; height: 3; radius: 2; color: twin.cyan; opacity: .52 }
            // Sloped bumper and front sensor/camera housing at the nose.
            Rectangle { x: parent.width*.80; y: parent.height*.20; width: parent.width*.15; height: parent.height*.58; radius: 7; color: "#17242c"; border.color: "#7090a0"; rotation: 8 }
            Rectangle { x: parent.width*.87; y: parent.height*.34; width: parent.width*.10; height: parent.height*.22; radius: 4; color: "#050c12"; border.color: twin.cyan }
            Rectangle { x: parent.width*.895; y: parent.height*.40; width: parent.width*.035; height: parent.height*.09; radius: 4; color: twin.cyan; opacity: .9 }
            // Characteristic silver M3 Pro side chevrons.
            Rectangle { x: parent.width*.31; y: parent.height*.62; width: parent.width*.25; height: parent.height*.09; radius: 2; color: "transparent"; border.color: "#bdcbcf"; border.width: 3; rotation: -8 }
            Rectangle { x: parent.width*.56; y: parent.height*.62; width: parent.width*.12; height: parent.height*.09; radius: 2; color: "transparent"; border.color: "#bdcbcf"; border.width: 3; rotation: 10 }
        }

        // Four mecanum wheel housings: two bright near wheels and two raised,
        // shaded far wheels make the base feel as wide as the real robot.
        Repeater { model: 2
            Item {
                readonly property int wheelIndex: index
                x: index === 0 ? parent.width*.10 : parent.width*.72
                y: parent.height*.725; width: parent.width*.19; height: parent.height*.18
                Rectangle { anchors.fill: parent; radius: width*.42; color: "#03080d"; border.color: "#718a95"; border.width: 1 }
                Rectangle { anchors.centerIn: parent; width: parent.width*.64; height: parent.height*.64; radius: width*.32; color: "#111f28"; border.color: "#315b70" }
                Repeater { model: 5
                    Rectangle { width: parent.width*.11; height: parent.height*.70; radius: width; color: "#81939a"; opacity: .78
                        x: parent.width*(.16 + index*.14); y: parent.height*.15
                        rotation: -37 + twin.wheelTravel*.65 * (twin.wheelSpeed(wheelIndex) >= 0 ? 1 : -1) }
                }
            }
        }
        Repeater { model: 2
            Item {
                x: index === 0 ? parent.width*.18 : parent.width*.80
                y: parent.height*.675; width: parent.width*.15; height: parent.height*.142; z: -1
                opacity: .78
                Rectangle { anchors.fill: parent; radius: width*.40; color: "#03080d"; border.color: "#557481" }
                Rectangle { anchors.centerIn: parent; width: parent.width*.60; height: parent.height*.60; radius: width*.30; color: "#16252d" }
            }
        }

        // The actual 7-inch console is a prominent forward-facing angled
        // panel, not a tiny rear detail. Its bezel and live cyan rows make the
        // twin immediately recognisable from the robot photos.
        Item { x: parent.width*.10; y: parent.height*.45; width: parent.width*.34; height: parent.height*.19; rotation: -17; transformOrigin: Item.Bottom
            Rectangle { anchors.fill: parent; radius: 6; color: "#172633"; border.color: "#7c9aaa"; border.width: 2 }
            Rectangle { anchors.margins: 10; anchors.fill: parent; radius: 3; color: "#041827"; border.color: "#287aa1" }
            Repeater { model: 4; Rectangle { x: 12; y: 16 + index*parent.height*.17; width: parent.width*.66; height: 2; color: twin.cyan; opacity: .38 } }
            Rectangle { anchors.right: parent.right; anchors.rightMargin: 13; anchors.top: parent.top; anchors.topMargin: 15; width: parent.width*.17; height: parent.height*.48; radius: 3; color: "#0b3450"; border.color: "#54bbeb" }
        }

        // The visible cable loop between controller, pedestal and arm is a
        // defining physical feature. A few quiet rounded segments imply it
        // without the cost of a painted path or shader.
        Item { x: parent.width*.34; y: parent.height*.43; width: parent.width*.29; height: parent.height*.22; rotation: 18
            Rectangle { x: 0; y: height*.14; width: width*.70; height: 5; radius: 3; color: "#080d12"; border.color: "#415663" }
            Rectangle { x: width*.62; y: height*.14; width: 5; height: height*.62; radius: 3; color: "#080d12"; border.color: "#415663" }
            Rectangle { x: width*.26; y: height*.73; width: width*.40; height: 5; radius: 3; color: "#080d12"; border.color: "#415663" }
        }

        // The real arm is mounted high above the deck on a braced cylindrical
        // pedestal, not directly on the chassis.  These rings and stanchions
        // form its unmistakable side-view profile.
        Rectangle { x: parent.width*.535; y: parent.height*.475; width: parent.width*.225; height: parent.height*.20; radius: height*.20; color: "#d0d9d7"; border.color: "#738d98"; border.width: 1 }
        Rectangle { x: parent.width*.548; y: parent.height*.493; width: parent.width*.179; height: parent.height*.155; radius: 4; color: "#17242c"; border.color: "#5f7d89" }
        Repeater { model: 4
            Rectangle { x: parent.width*(.56 + index*.041); y: parent.height*.49; width: parent.width*.011; height: parent.height*.16; radius: 2; color: "#c5d2d2"; border.color: "#728d98" }
        }
        Rectangle { x: parent.width*.515; y: parent.height*.635; width: parent.width*.25; height: parent.height*.038; radius: height*.48; color: "#e3e8e5"; border.color: "#77939f"; border.width: 1 }
        Rectangle { x: parent.width*.54; y: parent.height*.468; width: parent.width*.20; height: parent.height*.043; radius: height*.48; color: "#e3e8e5"; border.color: "#77939f"; border.width: 1 }
        Rectangle { x: parent.width*.565; y: parent.height*.452; width: parent.width*.15; height: parent.height*.04; radius: 5; color: "#dbe4e1"; border.color: "#77939f" }
        Rectangle { x: parent.width*.588; y: parent.height*.445; width: parent.width*.105; height: parent.height*.022; radius: 3; color: "#1a2630"; border.color: twin.cyan }

        // White / black servo arm. J1 sweeps its projection; J2–J5 bend a
        // serial chain in the physical arm plane. This mirrors the real pose
        // much better than the prior upright-stick diagram.
        Item {
            id: armYaw
            x: parent.width*.64; y: parent.height*.47; width: 1; height: 1
            rotation: twin.j1*.18; transformOrigin: Item.Center
            transform: Scale { origin.x: 0; origin.y: 0; xScale: -1; yScale: 1 }
            Behavior on rotation { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
            Rectangle { x: -17; y: -23; width: 34; height: 39; radius: 7; color: "#d7dedb"; border.color: "#6b8998"; border.width: 1 }
            Rectangle { x: -10; y: -16; width: 20; height: 19; radius: 3; color: "#15232c" }
            Item {
                id: shoulder
                width: 1; height: 1; rotation: -57 - twin.j2*.66; transformOrigin: Item.Center
                Behavior on rotation { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                // first double-sided white bracket, servo pocket and bolts
                Rectangle { x: -19; y: -parent.width*0; width: 38; height: twin.height*.205; radius: 7; color: "#d9e1df"; border.color: "#72909e"; rotation: 180; transformOrigin: Item.Bottom }
                Rectangle { x: -12; y: -twin.height*.15; width: 24; height: twin.height*.075; radius: 4; color: "#17242c"; rotation: 180; transformOrigin: Item.Bottom }
                Rectangle { x: -27; y: -twin.height*.18; width: 7; height: twin.height*.16; radius: 3; color: "#d9e1df"; border.color: "#72909e" }
                Rectangle { x: 20; y: -twin.height*.18; width: 7; height: twin.height*.16; radius: 3; color: "#d9e1df"; border.color: "#72909e" }
                Item {
                    id: elbow
                    y: -twin.height*.205; width: 1; height: 1; rotation: 38 + twin.j3*.60; transformOrigin: Item.Center
                    Behavior on rotation { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                    Rectangle { x: -18; y: -twin.height*.20; width: 36; height: twin.height*.20; radius: 7; color: "#e0e6e2"; border.color: "#72909e" }
                    Rectangle { x: -11; y: -twin.height*.14; width: 22; height: twin.height*.07; radius: 4; color: "#16232b" }
                    Rectangle { x: -25; y: -twin.height*.175; width: 7; height: twin.height*.15; radius: 3; color: "#e0e6e2"; border.color: "#72909e" }
                    Rectangle { x: 18; y: -twin.height*.175; width: 7; height: twin.height*.15; radius: 3; color: "#e0e6e2"; border.color: "#72909e" }
                    Item {
                        id: wrist
                        y: -twin.height*.20; width: 1; height: 1; rotation: -24 + twin.j4*.55; transformOrigin: Item.Center
                        Behavior on rotation { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                        Rectangle { x: -15; y: -twin.height*.15; width: 30; height: twin.height*.15; radius: 6; color: "#dce4e1"; border.color: "#72909e" }
                        Rectangle { x: -9; y: -twin.height*.10; width: 18; height: twin.height*.055; radius: 3; color: "#19262d" }
                        Rectangle { x: -21; y: -twin.height*.13; width: 6; height: twin.height*.105; radius: 3; color: "#dce4e1"; border.color: "#72909e" }
                        Rectangle { x: 15; y: -twin.height*.13; width: 6; height: twin.height*.105; radius: 3; color: "#dce4e1"; border.color: "#72909e" }
                        // The physical M3 Pro's DCW2 RGB-D camera is fixed to
                        // arm4, just behind the gripper.  It shares this wrist
                        // transform, so its forward gaze follows the arm.
                        Item { x: 13; y: -twin.height*.12; width: 37; height: 28; rotation: -13
                            Rectangle { anchors.fill: parent; radius: 5; color: "#101b24"; border.color: "#a3b8bd"; border.width: 1 }
                            Rectangle { x: 5; y: 6; width: 11; height: 16; radius: 4; color: "#06101a"; border.color: twin.cyan }
                            Rectangle { x: 7; y: 9; width: 7; height: 7; radius: 4; color: twin.cyan; opacity: .85 }
                            Rectangle { x: 21; y: 8; width: 9; height: 12; radius: 3; color: "#050b10"; border.color: "#617a85" }
                        }
                        Item {
                            id: tool
                            y: -twin.height*.15; width: 1; height: 1; rotation: twin.j5*.42; transformOrigin: Item.Center
                            Behavior on rotation { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                            Rectangle { x: -14; y: -15; width: 28; height: 24; radius: 5; color: "#1d2d36"; border.color: "#93aeb8" }
                            Rectangle { x: -23 - twin.gripper*.05; y: -26; width: 9; height: 31; radius: 4; color: "#ced9d7"; border.color: "#71909d"; rotation: -20 }
                            Rectangle { x: 14 + twin.gripper*.05; y: -26; width: 9; height: 31; radius: 4; color: "#ced9d7"; border.color: "#71909d"; rotation: 20 }
                            Rectangle { x: -3; y: -28; width: 6; height: 7; radius: 3; color: twin.mint }
                        }
                    }
                }
            }
        }
    }

    // TF end-effector point is an independent live check over the articulated view.
    Rectangle { visible: x > -50; x: twin.endpointX()-7; y: twin.endpointY()-7; width: 14; height: 14; radius: 7; color: "transparent"; border.color: twin.mint; border.width: 2; opacity: .82
        Rectangle { anchors.centerIn: parent; width: 4; height: 4; radius: 2; color: twin.mint }
        Behavior on x { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
    }
    Text { anchors.left: parent.left; anchors.bottom: parent.bottom; text: moving ? "LIVE DRIVE + ARM VECTOR" : "ROSMASTER M3 PRO · LIVE JOINT FEEDBACK"; color: moving ? mint : "#6f95aa"; font.pixelSize: 9; font.bold: true; font.letterSpacing: 1.1 }
}
