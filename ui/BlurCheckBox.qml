import QtQuick
import QtQuick.Templates as T

T.CheckBox {
    id: control
    implicitWidth: Math.max(implicitBackgroundWidth + leftInset + rightInset,
                            implicitContentWidth + leftPadding + rightPadding)
    implicitHeight: 28
    spacing: 8
    leftPadding: 0
    rightPadding: 4
    indicator: Rectangle {
        x: 0; y: (control.height - height) / 2
        width: 16; height: 16; radius: 3
        color: control.checked ? "#61d8ce" : "#303238"
        border.color: control.checked ? "#61d8ce" : "#92969f"
        Text {
            anchors.centerIn: parent
            text: "✓"; color: "#142725"; font.pixelSize: 13; font.bold: true
            visible: control.checked
        }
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
