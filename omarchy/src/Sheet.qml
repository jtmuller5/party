import QtQuick
import QtQuick.Controls

// A dialog in the middle of the window.
Popup {
    anchors.centerIn: Overlay.overlay
    modal: true
    focus: true
    padding: 24
    background: Rectangle { color: theme.background; border.color: Qt.alpha(theme.foreground, 0.25); radius: theme.radius }
    // Material's own dimming is a pale wash over a dark theme.
    Overlay.modal: Rectangle { color: Qt.rgba(0, 0, 0, 0.5) }
}
