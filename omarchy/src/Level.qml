import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: root
    property int level: 1
    property real progress: 0
    spacing: 8
    Label { text: qsTr("Level %1").arg(Number(root.level).toLocaleString(Qt.locale(), "f", 0)); font.pixelSize: 12; font.bold: true }
    Rectangle {
        implicitWidth: 120
        implicitHeight: 4
        radius: 2
        color: Qt.alpha(theme.foreground, 0.15)
        Rectangle {
            anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
            width: parent.width * Math.max(0, Math.min(1, root.progress))
            radius: 2
            color: theme.accent
        }
    }
}
