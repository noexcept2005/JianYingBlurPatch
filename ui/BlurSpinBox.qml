import QtQuick
import QtQuick.Templates as T

T.SpinBox {
    id: control
    implicitWidth: 140; implicitHeight: 32
    leftPadding: 30; rightPadding: 30; topPadding: 5; bottomPadding: 5
    validator: IntValidator { bottom: control.from; top: control.to }
    contentItem: TextInput {
        text: control.textFromValue(control.value, control.locale)
        color: control.enabled ? "#ffffff" : "#b9bdc7"
        selectionColor: "#33877f"; selectedTextColor: "#ffffff"
        font.pixelSize: 12
        horizontalAlignment: TextInput.AlignHCenter
        verticalAlignment: TextInput.AlignVCenter
        readOnly: !control.editable
        validator: control.validator
        inputMethodHints: Qt.ImhDigitsOnly
        onEditingFinished: {
            if (acceptableInput) {
                control.value = control.valueFromText(text, control.locale)
                control.valueModified()
            }
        }
    }
    up.indicator: Rectangle {
        x: control.width - width; width: 26; height: control.height
        color: control.up.pressed ? "#4a515b" : "#363b43"; radius: 3
        Text { anchors.centerIn: parent; text: "+"; color: "#ffffff"; font.pixelSize: 16 }
    }
    down.indicator: Rectangle {
        x: 0; width: 26; height: control.height
        color: control.down.pressed ? "#4a515b" : "#363b43"; radius: 3
        Text { anchors.centerIn: parent; text: "−"; color: "#ffffff"; font.pixelSize: 16 }
    }
    background: Rectangle { radius: 4; color: "#292c32"; border.color: control.activeFocus ? "#61d8ce" : "#555b66" }
}
