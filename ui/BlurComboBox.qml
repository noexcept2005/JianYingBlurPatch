import QtQuick
import QtQuick.Templates as T

T.ComboBox {
    id: control
    implicitWidth: 140; implicitHeight: 32
    leftPadding: 8; rightPadding: 24; topPadding: 5; bottomPadding: 5
    contentItem: Text {
        text: control.displayText
        color: control.enabled ? "#ffffff" : "#b9bdc7"
        font.pixelSize: 12
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    indicator: Text {
        x: control.width - width - 8; y: (control.height - height) / 2
        text: "▾"; color: "#ffffff"; font.pixelSize: 12
    }
    background: Rectangle {
        radius: 4; color: control.down ? "#3b414a" : "#292c32"
        border.color: control.activeFocus ? "#61d8ce" : "#555b66"
    }
    delegate: T.ItemDelegate {
        width: control.width; height: 30
        highlighted: control.highlightedIndex === index
        contentItem: Text {
            text: modelData
            color: "#ffffff"; font.pixelSize: 12
            leftPadding: 8; verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle { color: parent.highlighted ? "#3e6664" : "#2d3037" }
    }
    popup: T.Popup {
        y: control.height + 2; width: control.width
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 248)
        padding: 4
        closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside
        background: Rectangle { color: "#2d3037"; border.color: "#646b77"; radius: 4 }
        contentItem: ListView {
            clip: true; implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
        }
    }
}
