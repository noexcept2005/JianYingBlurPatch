import QtQuick
import QtQuick.Templates as T

T.Button {
    id: control
    implicitHeight: 32
    implicitWidth: Math.max(100, contentItem.implicitWidth + 24)
    padding: 8
    contentItem: Text {
        text: control.text
        color: control.enabled ? "#ffffff" : "#b9bdc7"
        font.pixelSize: 12
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        radius: 4
        color: control.down ? "#454b53" : control.hovered ? "#393e46" : "#2c3037"
        border.color: control.activeFocus ? "#61d8ce" : "#555b66"
    }
}
