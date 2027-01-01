import QtQuick
import QtQuick.Controls

// A project's app icon, or its colour and first letter when it has none.
Item {
    id: root
    property string name: ""
    property string tint: ""
    property string icon: ""
    implicitWidth: 28
    implicitHeight: 28

    Rectangle {
        id: tile
        anchors.fill: parent
        visible: picture.status !== Image.Ready
        radius: Math.min(6, theme.radius)
        color: /^#[0-9a-f]{6}$/i.test(root.tint) ? root.tint : theme.accent
        Label {
            anchors.centerIn: parent
            text: root.name.charAt(0).toUpperCase()
            font.pixelSize: root.height * 0.5
            font.bold: true
            color: (tile.color.r * 0.299 + tile.color.g * 0.587 + tile.color.b * 0.114) > 0.6 ? "black" : "white"
        }
    }
    Image {
        id: picture
        objectName: "icon"
        anchors.fill: parent
        source: root.icon
        sourceSize: Qt.size(128, 128)
        fillMode: Image.PreserveAspectFit
        mipmap: true
        asynchronous: true
    }
}
