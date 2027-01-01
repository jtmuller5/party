import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Joe's own agents, those at work first, and what the chosen one is like.
Item {
    id: root
    readonly property var agent: hub.agent
    signal partyAsked(string id)
    signal throwAsked(string agent)
    Say { id: say }

    function takeFocus() { if (visible) sideList.forceActiveFocus() }
    Shortcut { sequence: "Ctrl+Down"; enabled: root.visible; onActivated: sideList.beside(1) }
    Shortcut { sequence: "Ctrl+Up"; enabled: root.visible; onActivated: sideList.beside(-1) }

    component Heading: Label { Layout.topMargin: 12; font.pixelSize: 12; font.bold: true; opacity: 0.55 }
    component Body: Label { Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: 14; lineHeight: 1.15 }

    SideList {
        id: sideList
        objectName: "agents"
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom; topMargin: 8 }
        width: Math.min(340, root.width * 0.36)
        model: hub.agents
        current: hub.agentId
        note: row => qsTr("Level %1").arg(Number(row.level).toLocaleString(Qt.locale(), "f", 0))
        more: row => row.doing ? row.doing : [say.role(row.role)].concat(row.tags ?? []).join(" · ")
        onPicked: key => hub.openAgent(key)
    }
    Label {
        anchors { left: sideList.left; right: sideList.right; top: parent.top; margins: 24 }
        visible: hub.loaded && sideList.count === 0
        wrapMode: Text.Wrap
        horizontalAlignment: Text.AlignHCenter
        opacity: 0.6
        text: qsTr("No agents of your own yet. Make one in the phone app.")
    }
    Rectangle { id: divider; anchors { left: sideList.right; top: parent.top; bottom: parent.bottom } width: 1; color: Qt.alpha(theme.foreground, 0.12) }
    Label { anchors.centerIn: page; visible: !root.agent.id && sideList.count > 0; opacity: 0.6; text: qsTr("Pick an agent to see what it is like.") }

    Flickable {
        id: page
        anchors { left: divider.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        contentHeight: about.implicitHeight + 48
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        ColumnLayout {
            id: about
            visible: !!root.agent.id
            x: Math.max(24, (page.width - 760) / 2)
            y: 20
            width: page.width - x * 2
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Label { objectName: "agentName"; Layout.fillWidth: true; text: root.agent.title ?? ""; textFormat: Text.PlainText; elide: Text.ElideRight; font.pixelSize: 22; font.bold: true }
                Filled { objectName: "throwWith"; text: qsTr("Throw a party with it"); onClicked: root.throwAsked(root.agent.id) }
            }
            RowLayout {
                spacing: 16
                Label { text: say.role(root.agent.role); font.pixelSize: 13 }
                Level { level: root.agent.level ?? 1; progress: root.agent.progress ?? 0 }
                Label { text: root.agent.id ? qsTr("%Ln tasks done", "", root.agent.tasks) : ""; font.pixelSize: 12; opacity: 0.65 }
            }
            Label { visible: text !== ""; text: (root.agent.tags ?? []).join(" · "); textFormat: Text.PlainText; color: theme.accent; font.pixelSize: 13 }
            Body { visible: root.agent.proposes === true; text: qsTr("It proposes a change to its prompt. Read it in the phone app."); color: theme.colors.yellow ?? theme.accent }

            Heading { text: root.agent.now?.length ? qsTr("Doing now") : qsTr("Last did"); visible: !!(root.agent.now?.length || root.agent.last) }
            Repeater {
                model: root.agent.now?.length ? root.agent.now : root.agent.last ? [root.agent.last] : []
                delegate: Quiet {
                    required property var modelData
                    Layout.fillWidth: true
                    text: [modelData.title, say.status(modelData.status), modelData.partyTitle].filter(x => x).join(" · ")
                    onClicked: root.partyAsked(modelData.party)
                }
            }
            Heading { text: qsTr("How it works") }
            Body { text: root.agent.prompt ?? "" }
            Heading { text: qsTr("Skills"); visible: !!root.agent.skills?.length }
            Repeater {
                model: root.agent.skills ?? []
                delegate: ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 2
                    Body { text: modelData.name; font.bold: true }
                    Body { text: modelData.text; opacity: 0.75; font.pixelSize: 13 }
                }
            }
            Heading { text: qsTr("Notes to itself"); visible: !!root.agent.notes?.length }
            Repeater { model: root.agent.notes ?? []; delegate: Body { required property string modelData; text: "• " + modelData; font.pixelSize: 13 } }
        }
    }
}
