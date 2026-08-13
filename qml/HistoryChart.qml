import QtQuick 2.15

Canvas {
    id: chart
    property var samples: []
    property string field: ""
    property color accent: "#24b8ff"
    property real floor: NaN
    property real ceiling: NaN
    antialiasing: true

    function numbers() {
        var values = []
        for (var index = 0; index < samples.length; index++) {
            var number = Number(samples[index][field])
            if (isFinite(number)) values.push(number)
        }
        return values
    }
    onSamplesChanged: requestPaint()
    onFieldChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        var values = numbers()
        ctx.strokeStyle = "#17435d"
        ctx.lineWidth = 1
        ctx.globalAlpha = .75
        for (var row = 1; row < 3; row++) {
            var y = Math.round(height * row / 3) + .5
            ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke()
        }
        if (values.length < 2) return
        var low = isFinite(floor) ? floor : Math.min.apply(Math, values)
        var high = isFinite(ceiling) ? ceiling : Math.max.apply(Math, values)
        var range = high - low
        if (range < .001) { low -= 1; high += 1; range = high - low }
        else { low -= range * .12; high += range * .12; range = high - low }
        ctx.strokeStyle = accent
        ctx.lineWidth = 2.5
        ctx.globalAlpha = 1
        ctx.beginPath()
        for (var point = 0; point < values.length; point++) {
            var x = point * width / Math.max(1, values.length - 1)
            var y = height - ((values[point] - low) / range * height)
            if (point === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
        }
        ctx.stroke()
    }
}
