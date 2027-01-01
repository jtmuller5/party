import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Every project, and the parties and chats of the chosen one.
Item {
    id: root
    readonly property var project: hub.project
    signal partyAsked(string id)
    signal throwAsked(string project)
    Say { id: say }

    function takeFocus() { if (visible) sideList.forceActiveFocus() }
    Shortcut { sequence: "Ctrl+Down"; enabled: root.visible; onActivated: sideList.beside(1) }
    Shortcut { sequence: "Ctrl+Up"; enabled: root.visible; onActivated: sideList.beside(-1) }

    component Heading: Label { Layout.topMargin: 14; Layout.bottomMargin: 2; font.pixelSize: 12; font.bold: true; opacity: 0.55 }

    SideList {
        id: sideList
        objectName: "projects"
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; topMargin: 8 }
        width: Math.min(340, root.width * 0.36)
        model: hub.projects
        current: hub.projectId
        swatch: true
        toned: row => row.waiting === true
        note: row => row.waiting ? qsTr("Needs you") : row.busy ? qsTr("Working") : ""
        more: row => row.missing ? qsTr("Its folder is gone") : qsTr("Level %1").arg(Number(row.level).toLocaleString(Qt.locale(), "f", 0)) + (row.at ? " · " + say.when(row.at) : "")
        onPicked: key => hub.openProject(key)
    }
    Rectangle { id: divider; anchors { left: sideList.right; top: parent.top; bottom: parent.bottom } width: 1; color: Qt.alpha(theme.foreground, 0.12) }
    Label { anchors.centerIn: page; visible: !root.project.id && sideList.count > 0; opacity: 0.6; text: qsTr("Pick a project to see its parties.") }

    Flickable {
        id: page
        anchors { left: divider.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        contentHeight: about.implicitHeight + 48
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        ColumnLayout {
            id: about
            visible: !!root.project.id
            x: Math.max(24, (page.width - 760) / 2)
            y: 20
            width: page.width - x * 2
            spacing: 6
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Swatch { implicitWidth: 40; implicitHeight: 40; name: root.project.title ?? ""; tint: root.project.color ?? ""; icon: root.project.icon ?? "" }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Label { objectName: "projectName"; Layout.fillWidth: true; text: root.project.title ?? ""; textFormat: Text.PlainText; elide: Text.ElideRight; font.pixelSize: 20; font.bold: true }
                    Label { Layout.fillWidth: true; text: [root.project.machine, root.project.path].filter(x => x).join(" · "); textFormat: Text.PlainText; elide: Text.ElideMiddle; font.pixelSize: 12; opacity: 0.6 }
                }
                Filled { objectName: "throwHere"; text: qsTr("Throw a party here"); enabled: root.project.missing !== true; onClicked: root.throwAsked(root.project.id) }
            }
            Level { level: root.project.level ?? 1; progress: root.project.progress ?? 0 }

            Heading { visible: !!root.project.requests?.length; text: qsTr("Questions waiting for you"); color: theme.colors.yellow ?? theme.accent; opacity: 1 }
            Repeater {
                model: root.project.requests ?? []
                delegate: Label { required property string modelData; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: modelData; font.pixelSize: 14 }
            }
            Label { visible: !!root.project.requests?.length; text: qsTr("Answer these in the phone app."); font.pixelSize: 12; opacity: 0.6 }

            Heading { text: qsTr("Parties") }
            Label { visible: !root.project.parties?.length; text: qsTr("None yet."); font.pixelSize: 13; opacity: 0.6 }
            Repeater {
                model: root.project.parties ?? []
                delegate: Rectangle {
                    id: row
                    required property var modelData
                    Layout.fillWidth: true
                    implicitHeight: lines.implicitHeight + 20
                    radius: theme.radius
                    color: Qt.alpha(theme.foreground, mouse.containsMouse ? 0.09 : 0.04)
                    RowLayout {
                        id: lines
                        anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 12 }
                        spacing: 10
                        Mark { busy: row.modelData.busy; waiting: row.modelData.state === "asks" || row.modelData.state === "stalled" }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Label { Layout.fillWidth: true; text: row.modelData.title; textFormat: Text.PlainText; elide: Text.ElideRight; font.pixelSize: 14 }
                            Label { Layout.fillWidth: true; visible: text !== ""; text: row.modelData.headline; textFormat: Text.PlainText; elide: Text.ElideRight; font.pixelSize: 12; opacity: 0.65 }
                        }
                        Label { text: say.state(row.modelData); font.pixelSize: 12; opacity: 0.7 }
                    }
                    MouseArea { id: mouse; anchors.fill: parent; hoverEnabled: true; onClicked: root.partyAsked(row.modelData.key) }
                }
            }
            Heading { visible: !!root.project.chats?.length; text: qsTr("Latest chats") }
            Repeater {
                model: root.project.chats ?? []
                delegate: RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 10
                    Mark { busy: modelData.busy }
                    Label { Layout.fillWidth: true; text: modelData.title; textFormat: Text.PlainText; elide: Text.ElideRight; font.pixelSize: 13 }
                    Label { text: say.when(modelData.at); font.pixelSize: 11; opacity: 0.5 }
                }
            }
        }
    }
}
