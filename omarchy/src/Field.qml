import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic

// A box to write in, which grows with its words up to `most`.
Rectangle {
    id: root
    property alias text: written.text
    property alias placeholder: written.placeholderText
    property alias area: written
    property int least: 0
    property int most: 200
    property bool sends: true // Enter sends, and Shift+Enter starts a line; otherwise Ctrl+Enter sends
    signal sent()

    implicitHeight: Math.max(least, Math.min(written.implicitHeight, most)) + 16
    radius: theme.radius
    color: Qt.alpha(theme.foreground, 0.05)
    border.color: written.activeFocus ? theme.accent : Qt.alpha(theme.foreground, 0.2)

    function put(words) {
        written.text = words
        written.cursorPosition = written.length
    }

    Basic.ScrollView {
        anchors { fill: parent; margins: 8 }
        Basic.ScrollBar.horizontal.policy: Basic.ScrollBar.AlwaysOff
        // Material's text area floats its placeholder up as a label.
        Basic.TextArea {
            id: written
            objectName: root.objectName + "Area"
            wrapMode: TextEdit.Wrap
            textFormat: TextEdit.PlainText
            placeholderTextColor: Qt.alpha(theme.foreground, 0.45)
            color: theme.foreground
            selectionColor: theme.accent
            selectedTextColor: theme.accentForeground
            font.pixelSize: 14
            background: null
            KeyNavigation.priority: KeyNavigation.BeforeItem
            Keys.onPressed: event => {
                if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
                    return
                if (root.sends ? !(event.modifiers & Qt.ShiftModifier) : !!(event.modifiers & Qt.ControlModifier)) {
                    event.accepted = true
                    if (!event.isAutoRepeat)
                        root.sent()
                }
            }
        }
    }
}
