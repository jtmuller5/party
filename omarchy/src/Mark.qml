import QtQuick

// Working, waiting for him, or neither.
Item {
    id: root
    property bool busy: false
    property bool waiting: false
    implicitWidth: 10
    implicitHeight: 10

    Rectangle {
        anchors.centerIn: parent
        width: 8
        height: 8
        radius: 4
        color: root.waiting ? theme.colors.yellow ?? "orange" : root.busy ? theme.colors.green ?? "green" : "transparent"
        border.color: root.waiting || root.busy ? "transparent" : Qt.alpha(theme.foreground, 0.3)
        SequentialAnimation on opacity {
            running: root.busy && !root.waiting && root.visible && Qt.application.state === Qt.ApplicationActive
            loops: Animation.Infinite
            NumberAnimation { to: 0.35; duration: 700; easing.type: Easing.InOutQuad }
            NumberAnimation { to: 1; duration: 700; easing.type: Easing.InOutQuad }
            onStopped: parent.opacity = 1
        }
    }
}
