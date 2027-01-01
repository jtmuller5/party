import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic

Basic.Button {
    id: root
    focusPolicy: Qt.NoFocus
    padding: 9
    leftPadding: 16
    rightPadding: 16
    opacity: enabled ? 1 : 0.4
    background: Rectangle {
        radius: theme.radius
        color: root.down ? Qt.darker(theme.accent, 1.2) : root.hovered ? Qt.lighter(theme.accent, 1.1) : theme.accent
    }
    contentItem: Label {
        text: root.text
        font.pixelSize: 13
        font.bold: true
        color: theme.accentForeground
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        textFormat: Text.PlainText
    }
}
