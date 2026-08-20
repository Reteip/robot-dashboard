import QtQuick 2.15

// Product-style 2D arm link, anchored at its lower joint (0, 0) and extending up.
Item {
    id: link
    property real length: 100
    property real linkWidth: 38
    property color railColor: "#e6e8e5"
    property color coreColor: "#20272b"

    Rectangle { x: -link.linkWidth * .34; y: -link.length; width: link.linkWidth * .68; height: link.length; radius: link.linkWidth * .10; color: link.coreColor; border.color: "#080d10"; border.width: 1 }
    Rectangle { x: -link.linkWidth * .50; y: -link.length; width: link.linkWidth * .17; height: link.length * .92; radius: link.linkWidth * .08; color: link.railColor; border.color: "#939b9c"; border.width: 1 }
    Rectangle { x: link.linkWidth * .33; y: -link.length; width: link.linkWidth * .17; height: link.length * .92; radius: link.linkWidth * .08; color: link.railColor; border.color: "#939b9c"; border.width: 1 }
    Rectangle { x: -link.linkWidth * .50; y: -link.length; width: link.linkWidth; height: link.linkWidth * .18; radius: link.linkWidth * .07; color: link.railColor; border.color: "#8d9596"; border.width: 1 }
    Rectangle { x: -link.linkWidth * .42; y: -link.length * .55; width: link.linkWidth * .84; height: link.linkWidth * .13; radius: link.linkWidth * .05; color: link.railColor; border.color: "#909899"; border.width: 1 }
    Rectangle { x: -link.linkWidth * .28; y: -link.length * .75; width: link.linkWidth * .56; height: link.linkWidth * .08; radius: link.linkWidth * .03; color: "#11181c" }
    Rectangle { x: -link.linkWidth * .43; y: -link.linkWidth * .20; width: link.linkWidth * .86; height: link.linkWidth * .34; radius: link.linkWidth * .11; color: "#151c20"; border.color: link.railColor; border.width: 1 }
    Repeater { model: 4; delegate: Rectangle { width: link.linkWidth * .11; height: width; radius: width / 2; color: "#d5d8d4"; x: index < 2 ? -link.linkWidth * .38 : link.linkWidth * .27; y: -link.length + (index % 2 ? link.length * .70 : link.length * .18) } }
}
