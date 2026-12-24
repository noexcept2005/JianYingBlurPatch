import QtQuick
import QtQuick.Templates as T

T.RadioButton {
    id: control
    implicitHeight: 30
    spacing: 8
    leftPadding: 0
    rightPadding: 4
    indicator: Rectangle {
        x: 0; y: (control.height - height) / 2
        width: 16; height: 16; radius: 8
        color: "#292c32"
        border.width: control.checked ? 4 : 1
        border.color: control.checked ? "#61d8ce" : "#a4a8b2"
    }
    contentItem: Text {
        text: control.text
        leftPadding: control.indicator.width + control.spacing
        verticalAlignment: Text.AlignVCenter
        color: "#ffffff"
        font.pixelSize: 12
        elide: Text.ElideRight
    }
}
