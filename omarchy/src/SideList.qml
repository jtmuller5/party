import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The list down the left of every page: a mark, a title, and a line or two about it.
ListView {
    id: root
    property string current: ""
    property var note: row => ""     // beside the title
    property var more: row => ""     // the line beneath
    property var toned: row => false // whether the note stands out
    property var waiting: row => row.waiting === true
    property bool swatch: false      // a project's icon in place of the mark
    property bool marked: false      // with the mark on its corner
    property var project: row => row.title
    signal picked(string key)
    Say { id: say }

    clip: true
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}

    function keys() {
        return Array.from({ length: count }, (x, i) => model.data(model.index(i, 0), Qt.UserRole)).filter(r => r.kind !== "heading").map(r => r.key)
    }
    function beside(by) {
        const all = keys()
        const at = all.indexOf(current)
        const next = at < 0 ? 0 : Math.max(0, Math.min(all.length - 1, at + by))
        if (all.length)
            picked(all[next])
    }

    delegate: Item {
        id: line
        required property var row
        required property int index
        readonly property bool heading: row.kind === "heading"
        readonly property bool here: !heading && row.key === root.current
        objectName: "row-" + row.key
        width: ListView.view.width
        height: heading ? 34 : body.implicitHeight + 16

        Label {
            visible: line.heading
            anchors { left: parent.left; bottom: parent.bottom; leftMargin: 16; bottomMargin: 6 }
            text: line.heading ? say.heading(line.row.heading) : ""
            font.pixelSize: 11
            font.bold: true
            opacity: 0.55
        }
        Rectangle {
            visible: !line.heading
            anchors { fill: parent; leftMargin: 8; rightMargin: 8 }
            radius: theme.radius
            color: line.here ? Qt.alpha(theme.accent, 0.2) : mouse.containsMouse ? Qt.alpha(theme.foreground, 0.06) : "transparent"
        }
        RowLayout {
            id: body
            visible: !line.heading
            anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 16; rightMargin: 16 }
            spacing: 10
            Mark {
                visible: !root.swatch
                Layout.alignment: Qt.AlignTop
                Layout.topMargin: 5
                busy: line.row.busy === true
                waiting: root.waiting(line.row)
            }
            Swatch {
                visible: root.swatch
                name: line.heading ? "" : root.project(line.row) ?? ""
                tint: line.row.color ?? ""
                icon: line.row.icon ?? ""
                Rectangle {
                    anchors { right: parent.right; bottom: parent.bottom; margins: -4 }
                    visible: root.marked && (corner.busy || corner.waiting)
                    width: 12
                    height: 12
                    radius: 6
                    color: theme.background
                    Mark { id: corner; anchors.centerIn: parent; busy: line.row.busy === true; waiting: !line.heading && root.waiting(line.row) }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Label {
                        Layout.fillWidth: true
                        text: line.row.title ?? ""
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.pixelSize: 14
                    }
                    Label {
                        text: line.heading ? "" : root.note(line.row)
                        textFormat: Text.PlainText
                        font.pixelSize: 11
                        font.bold: root.toned(line.row)
                        color: root.toned(line.row) ? theme.colors.yellow ?? theme.accent : theme.foreground
                        opacity: root.toned(line.row) ? 1 : 0.6
                    }
                }
                Label {
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: line.heading ? "" : root.more(line.row)
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: 12
                    opacity: 0.6
                }
            }
        }
        MouseArea {
            id: mouse
            anchors.fill: parent
            enabled: !line.heading
            hoverEnabled: true
            onClicked: root.picked(line.row.key)
        }
        Accessible.role: heading ? Accessible.Heading : Accessible.ListItem
        Accessible.name: heading ? say.heading(row.heading) : row.title ?? ""
        Accessible.onPressAction: if (!heading) root.picked(row.key)
    }
}
