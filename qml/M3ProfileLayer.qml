import QtQuick 2.15

Item {
    id: layer
    property url source
    property real originX: 0
    property real originY: 0
    property real scaleFactor: 1
    Image {
        source: layer.source
        x: -layer.originX * layer.scaleFactor
        y: -layer.originY * layer.scaleFactor
        scale: layer.scaleFactor
        smooth: true
        mipmap: true
    }
}
