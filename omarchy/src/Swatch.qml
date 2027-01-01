import QtQuick
import QtQuick.Controls

// A project's colour and first letter.
Rectangle {
    id: root
    property string name: ""
    property string tint: ""
    implicitWidth: 28
    implicitHeight: 28
    radius: Math.min(6, theme.radius)
    color: /^#[0-9a-f]{6}$/i.test(tint) ? tint : theme.accent
    Label {
        anchors.centerIn: parent
        text: root.name.charAt(0).toUpperCase()
        font.pixelSize: root.height * 0.5
        font.bold: true
        color: (root.color.r * 0.299 + root.color.g * 0.587 + root.color.b * 0.114) > 0.6 ? "black" : "white"
    }
}
