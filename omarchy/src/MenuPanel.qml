import QtQuick

// What a menu is drawn on. Material's own is only a shadow's colour away from the window.
Rectangle {
    implicitWidth: 200
    radius: theme.radius
    color: theme.background
    border.color: Qt.alpha(theme.foreground, 0.25)
    Rectangle { anchors.fill: parent; radius: parent.radius; color: Qt.alpha(theme.foreground, 0.05) }
}
