import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic

Basic.Button {
    id: root
    property bool on: false
    focusPolicy: Qt.NoFocus
    padding: 8
    leftPadding: 12
    rightPadding: 12
    opacity: enabled ? 1 : 0.4
    background: Rectangle {
        radius: theme.radius
        color: root.on ? Qt.alpha(theme.accent, 0.25) : Qt.alpha(theme.foreground, root.down ? 0.16 : root.hovered ? 0.1 : 0.05)
        border.color: root.on ? theme.accent : "transparent"
    }
    contentItem: Label {
        text: root.text
        font.pixelSize: 13
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
    }
}
