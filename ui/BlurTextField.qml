import QtQuick
import QtQuick.Templates as T

T.TextField {
    id: control
    implicitHeight: 32
    implicitWidth: 140
    color: enabled ? "#ffffff" : "#b9bdc7"
    placeholderTextColor: "#a9afbb"
    selectionColor: "#33877f"
    selectedTextColor: "#ffffff"
    font.pixelSize: 12
    leftPadding: 8; rightPadding: 8; topPadding: 6; bottomPadding: 6
    verticalAlignment: TextInput.AlignVCenter
    background: Rectangle {
        radius: 4; color: "#292c32"
        border.color: control.activeFocus ? "#61d8ce" : "#555b66"
    }
}
