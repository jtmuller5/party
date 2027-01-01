import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Basic as Basic
import QtQuick.Controls.Material
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 1180
    height: 780
    minimumWidth: 760
    minimumHeight: 480
    visible: true
    title: "Party"
    color: theme.background

    Material.theme: theme.light ? Material.Light : Material.Dark
    Material.accent: theme.accent
    Material.background: theme.background
    Material.foreground: theme.foreground

    readonly property bool rightToLeft: Qt.application.layoutDirection === Qt.RightToLeft
    readonly property bool ready: hub.connected && !hub.refused
    property string page: "parties"
    property string notice: ""
    readonly property var shownPage: page === "parties" ? parties : page === "agents" ? agents : projects

    Binding { target: hub; property: "shown"; value: win.active }
    onPageChanged: shownPage.takeFocus()
    onReadyChanged: if (ready) shownPage.takeFocus()

    function openParty(id) {
        page = "parties"
        parties.openParty(id)
    }
    Connections {
        target: hub
        function onProblem(why) { if (!throwSheet.opened) win.notice = why }
        function onThrown(id) { win.openParty(id) }
        function onKept(folders) { win.notice = qsTr("Kept work that wasn't merged, in %1").arg(folders.join(", ")) }
        function onPartyOpened() { win.notice = "" }
    }

    Shortcut { sequence: "Ctrl+1"; enabled: win.ready; onActivated: win.page = "parties" }
    Shortcut { sequence: "Ctrl+2"; enabled: win.ready; onActivated: win.page = "agents" }
    Shortcut { sequence: "Ctrl+3"; enabled: win.ready; onActivated: win.page = "projects" }
    Shortcut { sequence: "Ctrl+N"; enabled: win.ready; onActivated: throwSheet.start(win.page === "projects" ? hub.projectId : "", "") }
    Shortcut { sequence: "Ctrl+R"; enabled: win.ready; onActivated: hub.refresh() }
    Shortcut { sequence: "Ctrl+Q"; onActivated: Qt.quit() }
    Shortcut { sequences: ["F1", "Ctrl+?"]; onActivated: help.open() }

    component Page: Item {
        anchors { left: parent.left; right: parent.right; top: bar.bottom; bottom: parent.bottom }
        LayoutMirroring.enabled: win.rightToLeft
        LayoutMirroring.childrenInherit: true
    }

    Item {
        id: bar
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: visible ? 44 : 0
        visible: win.ready
        LayoutMirroring.enabled: win.rightToLeft
        LayoutMirroring.childrenInherit: true
        Row {
            id: tabs
            anchors { left: parent.left; leftMargin: 12; top: parent.top; bottom: parent.bottom }
            Repeater {
                model: [{ page: "parties", name: qsTr("Parties") }, { page: "agents", name: qsTr("Agents") }, { page: "projects", name: qsTr("Projects") }]
                delegate: Item {
                    id: tab
                    required property var modelData
                    readonly property bool here: win.page === modelData.page
                    objectName: "tab-" + modelData.page
                    width: tabName.implicitWidth + 24 + (count.visible ? count.width + 6 : 0)
                    height: parent.height
                    Accessible.role: Accessible.PageTab
                    Accessible.name: modelData.name
                    Label {
                        id: tabName
                        anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter }
                        text: tab.modelData.name
                        font.pixelSize: 14
                        font.bold: true
                        opacity: tab.here ? 1 : tabMouse.containsMouse ? 0.85 : 0.55
                    }
                    Rectangle {
                        id: count
                        anchors { left: tabName.right; leftMargin: 6; verticalCenter: parent.verticalCenter }
                        visible: tab.modelData.page === "parties" && hub.waiting > 0
                        width: Math.max(18, number.implicitWidth + 10)
                        height: 18
                        radius: 9
                        color: theme.colors.yellow ?? "orange"
                        Label { id: number; anchors.centerIn: parent; text: Number(hub.waiting).toLocaleString(Qt.locale(), "f", 0); font.pixelSize: 11; font.bold: true; color: "black" }
                    }
                    Rectangle {
                        anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: 12; rightMargin: 12 }
                        height: 2
                        visible: tab.here
                        color: theme.accent
                    }
                    MouseArea { id: tabMouse; anchors.fill: parent; hoverEnabled: true; onClicked: win.page = tab.modelData.page }
                }
            }
        }
        Label {
            objectName: "notice"
            anchors { left: tabs.right; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 20; rightMargin: 16 }
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
            textFormat: Text.PlainText
            font.pixelSize: 12
            color: theme.colors.red ?? "red"
            text: win.notice !== "" ? win.notice : hub.offline ? qsTr("The Party server isn't answering. Check that Tailscale is connected.") : ""
            ToolTip.visible: truncated && noticeMouse.containsMouse
            ToolTip.text: text
            MouseArea { id: noticeMouse; anchors.fill: parent; hoverEnabled: true; onClicked: win.notice = "" }
        }
        Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: 1; color: Qt.alpha(theme.foreground, 0.12) }
    }

    Page {
        visible: win.ready && win.page === "parties"
        PartiesPage {
            id: parties
            anchors.fill: parent
            onThrowAsked: throwSheet.start("", "")
            onExtendAsked: extend.open()
            onProjectAsked: id => { hub.openProject(id); win.page = "projects" }
            onAskFirst: (title, body, label, act) => ask.show(title, body, label, act)
        }
    }
    Page {
        visible: win.ready && win.page === "agents"
        AgentsPage { id: agents; anchors.fill: parent; onPartyAsked: id => win.openParty(id); onThrowAsked: agent => throwSheet.start("", agent) }
    }
    Page {
        visible: win.ready && win.page === "projects"
        ProjectsPage { id: projects; anchors.fill: parent; onPartyAsked: id => win.openParty(id); onThrowAsked: project => throwSheet.start(project, "") }
    }

    // ---- until it knows a server

    Loader {
        anchors.fill: parent
        active: !win.ready
        sourceComponent: Item {
            LayoutMirroring.enabled: win.rightToLeft
            LayoutMirroring.childrenInherit: true
            component Line: Basic.TextField {
                Layout.fillWidth: true
                padding: 10
                color: theme.foreground
                placeholderTextColor: Qt.alpha(theme.foreground, 0.45)
                selectionColor: theme.accent
                selectedTextColor: theme.accentForeground
                font.pixelSize: 14
                background: Rectangle { radius: theme.radius; color: Qt.alpha(theme.foreground, 0.05); border.color: parent.activeFocus ? theme.accent : Qt.alpha(theme.foreground, 0.2) }
                onAccepted: connectButton.clicked()
            }
            ColumnLayout {
                anchors.centerIn: parent
                width: Math.min(440, parent.width - 60)
                spacing: 12
                Label { text: qsTr("Connect to your Party server"); font.pixelSize: 20; font.bold: true }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    font.pixelSize: 13
                    opacity: 0.75
                    text: hub.refused ? qsTr("The server no longer accepts the token kept here.") : qsTr("The server's own computer shows its token with: uv run party-server --print-token")
                }
                Line { id: address; objectName: "address"; text: hub.server; placeholderText: "http://100.64.0.5:8140"; inputMethodHints: Qt.ImhUrlCharactersOnly; Component.onCompleted: if (text === "") forceActiveFocus() }
                Line { id: key; objectName: "token"; echoMode: TextInput.Password; placeholderText: qsTr("Token"); Component.onCompleted: if (address.text !== "") forceActiveFocus() }
                Label { Layout.fillWidth: true; visible: text !== ""; wrapMode: Text.Wrap; textFormat: Text.PlainText; color: theme.colors.red ?? "red"; text: win.notice }
                Filled {
                    id: connectButton
                    objectName: "connect"
                    Layout.alignment: Qt.AlignRight
                    text: hub.connecting ? qsTr("Connecting…") : qsTr("Connect")
                    enabled: !hub.connecting && address.text.trim() !== "" && key.text.trim() !== ""
                    onClicked: { win.notice = ""; hub.connectTo(address.text, key.text) }
                }
            }
        }
    }

    // ---- dialogs

    ThrowSheet { id: throwSheet; rightToLeft: win.rightToLeft; onClosed: win.shownPage.takeFocus() }

    Sheet {
        id: extend
        objectName: "extend"
        width: Math.min(520, win.width - 40)
        onOpened: { added.put(""); added.area.forceActiveFocus() }
        onClosed: win.shownPage.takeFocus()
        function go() {
            if (added.text.trim() === "")
                return
            hub.extend(added.text)
            close()
        }
        contentItem: ColumnLayout {
            spacing: 10
            LayoutMirroring.enabled: win.rightToLeft
            LayoutMirroring.childrenInherit: true
            Label { text: qsTr("Add to the goal"); font.pixelSize: 17; font.bold: true }
            Field { id: added; objectName: "added"; Layout.fillWidth: true; least: 70; sends: false; placeholder: qsTr("Also look at what it would cost to run."); onSent: extend.go() }
            Label {
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                font.pixelSize: 12
                opacity: 0.65
                text: hub.party.status === "done" || hub.party.status === "stopped" ? qsTr("The party starts again with this added to its goal.") : qsTr("The coordinator plans it in.")
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 8
                Quiet { text: qsTr("Cancel"); onClicked: extend.close() }
                Filled { text: qsTr("Add"); enabled: added.text.trim() !== ""; onClicked: extend.go() }
            }
        }
    }

    Sheet {
        id: ask
        objectName: "ask"
        property string heading
        property string body
        property string goText
        property var act: null
        function show(title, text, label, then) { heading = title; body = text; goText = label; act = then; open() }
        function go() {
            if (!opened)
                return
            close()
            act()
        }
        onClosed: win.shownPage.takeFocus()
        contentItem: ColumnLayout {
            spacing: 14
            focus: true
            LayoutMirroring.enabled: win.rightToLeft
            LayoutMirroring.childrenInherit: true
            Keys.onReturnPressed: event => { if (!event.isAutoRepeat) ask.go() }
            Keys.onEnterPressed: event => { if (!event.isAutoRepeat) ask.go() }
            Label { Layout.preferredWidth: 400; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: ask.heading; font.pixelSize: 17; font.bold: true }
            Label { Layout.preferredWidth: 400; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: ask.body; font.pixelSize: 13 }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 8
                Quiet { text: qsTr("Cancel"); onClicked: ask.close() }
                Filled { objectName: "askGo"; text: ask.goText; onClicked: ask.go() }
            }
        }
    }

    Sheet {
        id: help
        objectName: "help"
        onClosed: win.shownPage.takeFocus()
        contentItem: ColumnLayout {
            spacing: 8
            LayoutMirroring.enabled: win.rightToLeft
            LayoutMirroring.childrenInherit: true
            // An open dialog keeps the window's own shortcuts from working.
            Shortcut { sequences: ["F1", "Ctrl+?"]; enabled: help.opened; onActivated: help.close() }
            Repeater {
                model: [
                    { keys: "Ctrl+1 2 3", action: qsTr("Go to Parties, Agents or Projects") },
                    { keys: "Ctrl+N", action: qsTr("Throw a party") },
                    { keys: "Ctrl+↑ ↓", action: qsTr("Go to the one above or below") },
                    { keys: "Enter", action: qsTr("Send") },
                    { keys: "Shift+Enter", action: qsTr("New line") },
                    { keys: "Esc", action: qsTr("Leave a thread") },
                    { keys: "Ctrl+.", action: qsTr("Stop the party, after a question") },
                    { keys: "Ctrl+R", action: qsTr("Read everything again") },
                    { keys: "F1", action: qsTr("Show or hide the shortcuts") },
                    { keys: "Ctrl+Q", action: qsTr("Quit") }
                ]
                delegate: RowLayout {
                    required property var modelData
                    spacing: 24
                    Label { Layout.preferredWidth: 100; text: modelData.keys; color: theme.accent; font.bold: true }
                    Label { text: modelData.action }
                }
            }
        }
    }
}
