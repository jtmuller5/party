import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

// Every party, those that wait for him first, and the one that is open.
Item {
    id: root
    readonly property var party: hub.party
    readonly property bool open: hub.partyId !== ""
    readonly property bool inThread: hub.threadId !== 0
    readonly property bool going: party.status === "running"
    property var drafts: ({})
    signal throwAsked()
    signal askFirst(string title, string body, string label, var act)
    signal extendAsked()
    signal projectAsked(string id)
    Say { id: say }

    function takeFocus() {
        if (visible && open)
            box.area.forceActiveFocus()
        else if (visible)
            sideList.forceActiveFocus()
    }
    function draftKey() { return hub.partyId + "/" + hub.threadId }
    // Words typed and not sent stay with the place they were typed.
    function moveTo(change) {
        drafts[draftKey()] = box.text
        change()
        box.put(drafts[draftKey()] ?? "")
        takeFocus()
    }
    function openParty(id) { moveTo(() => hub.openParty(id)) }
    function openThread(id) { moveTo(() => hub.openThread(id)) }
    function send() {
        const words = box.text
        if (words.trim() === "")
            return
        box.put("")
        if (inThread)
            hub.comment(hub.threadId, words)
        else
            hub.tellCoordinator(words)
    }
    function askStop() {
        if (going)
            askFirst(qsTr("Stop this party?"), qsTr("Every agent in it stops where it is. Files, branches and posts stay, and you can resume it."), qsTr("Stop"), () => hub.stop())
    }

    Connections {
        target: hub
        function onNotSent(party, thread, text) {
            const at = party + "/" + thread
            if (at === root.draftKey())
                box.put(box.text === "" ? text : text + "\n" + box.text)
            else
                root.drafts[at] = text
        }
    }

    Shortcut { sequence: "Ctrl+Down"; enabled: root.visible; onActivated: sideList.beside(1) }
    Shortcut { sequence: "Ctrl+Up"; enabled: root.visible; onActivated: sideList.beside(-1) }
    Shortcut { sequence: "Ctrl+."; enabled: root.visible && root.open && root.going; onActivated: root.askStop() }
    Shortcut { sequence: "Escape"; enabled: root.visible && root.inThread; onActivated: root.openThread(0) }

    Item {
        id: side
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        width: Math.min(340, root.width * 0.36)
        Filled {
            id: start
            objectName: "throw"
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 12 }
            text: qsTr("Throw a party")
            onClicked: root.throwAsked()
        }
        SideList {
            id: sideList
            objectName: "parties"
            anchors { left: parent.left; right: parent.right; top: start.bottom; bottom: parent.bottom; topMargin: 4 }
            model: hub.parties
            current: hub.partyId
            swatch: true
            marked: true
            project: row => row.project
            waiting: row => row.state === "asks" || row.state === "stalled"
            toned: row => row.state === "asks" || row.state === "stalled"
            note: row => say.state(row)
            more: row => row.project + " · " + say.when(row.at)
            onPicked: key => root.openParty(key)
        }
        Label {
            anchors { left: parent.left; right: parent.right; top: start.bottom; margins: 24 }
            visible: hub.loaded && sideList.count === 0
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            opacity: 0.6
            text: qsTr("Give a goal to a coordinator. It starts engineers, researchers and verifiers, and they work it out in a feed you can read and join.")
        }
    }
    Rectangle { id: divider; anchors { left: side.right; top: parent.top; bottom: parent.bottom } width: 1; color: Qt.alpha(theme.foreground, 0.12) }

    Label {
        anchors.centerIn: pane
        visible: !root.open
        opacity: 0.6
        text: sideList.count ? qsTr("Pick a party to see what it is doing.") : ""
    }

    Item {
        id: pane
        anchors { left: divider.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        readonly property int inset: Math.max(20, (width - 820) / 2)

        ColumnLayout {
            id: crown
            visible: root.open
            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: pane.inset; rightMargin: pane.inset; topMargin: 16 }
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Quiet {
                    objectName: "back"
                    visible: root.inThread
                    text: qsTr("Back")
                    onClicked: root.openThread(0)
                }
                Label {
                    objectName: "heading"
                    Layout.fillWidth: true
                    text: root.inThread ? hub.threadTitle : root.party.title ?? ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: 20
                    font.bold: true
                }
                Quiet {
                    objectName: "more"
                    visible: !root.inThread && root.party.read === true
                    text: qsTr("Manage") + "  ▾"
                    onClicked: manage.popup(this, 0, height + 4)
                }
            }
            Label {
                Layout.fillWidth: true
                visible: !root.inThread
                elide: Text.ElideRight
                textFormat: Text.PlainText
                font.pixelSize: 12
                opacity: 0.65
                text: [root.party.crashing ? qsTr("Under review") : root.going ? (root.party.busy ? qsTr("Working") : qsTr("Waiting")) : say.state({ state: root.party.status, count: 0 }),
                       root.party.total ? qsTr("%1 of %2 tasks done").arg(Number(root.party.done).toLocaleString(Qt.locale(), "f", 0)).arg(Number(root.party.total).toLocaleString(Qt.locale(), "f", 0)) : "",
                       root.party.project ?? ""].filter(x => x).join(" · ")
            }
            // Who is in it, those at work first.
            Flow {
                Layout.fillWidth: true
                visible: !root.inThread && hub.crew.length > 0
                spacing: 6
                Repeater {
                    model: hub.crew
                    delegate: Rectangle {
                        id: chip
                        required property var modelData
                        objectName: "crew-" + modelData.id
                        width: who.implicitWidth + 32
                        height: 26
                        radius: Math.min(13, theme.radius)
                        color: Qt.alpha(theme.foreground, over.containsMouse ? 0.12 : 0.06)
                        Mark {
                            anchors { left: parent.left; leftMargin: 9; verticalCenter: parent.verticalCenter }
                            busy: chip.modelData.busy
                            waiting: chip.modelData.status === "stuck" || chip.modelData.status === "failed"
                        }
                        Label {
                            id: who
                            anchors { left: parent.left; leftMargin: 23; verticalCenter: parent.verticalCenter }
                            text: chip.modelData.name
                            textFormat: Text.PlainText
                            font.pixelSize: 12
                        }
                        MouseArea {
                            id: over
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.LeftButton | Qt.RightButton
                            onClicked: event => {
                                if (event.button === Qt.RightButton)
                                    member.openFor(chip.modelData)
                                else if (chip.modelData.thread)
                                    root.openThread(chip.modelData.thread)
                            }
                        }
                        ToolTip.visible: over.containsMouse
                        ToolTip.delay: 300
                        ToolTip.text: [say.role(modelData.role) + " · " + say.status(modelData.status), modelData.task, modelData.doing].filter(x => x).join("\n")
                    }
                }
            }
            Rectangle {
                Layout.fillWidth: true
                visible: !root.inThread && root.party.status === "stalled"
                implicitHeight: stalled.implicitHeight + 20
                radius: theme.radius
                color: Qt.alpha(theme.colors.yellow ?? "orange", 0.15)
                Label {
                    id: stalled
                    anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: 12 }
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    font.pixelSize: 13
                    text: (root.party.note || qsTr("It stopped making progress.")) + " " + qsTr("Write to the coordinator to get it going again.")
                }
            }
        }

        component Rows: ListView {
            id: rows
            anchors { left: parent.left; right: parent.right; top: crown.bottom; bottom: foot.top; topMargin: 12; bottomMargin: 8 }
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            cacheBuffer: 1500
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                id: line
                required property var row
                width: ListView.view.width
                height: post.implicitHeight
                Post {
                    id: post
                    objectName: "post-" + line.row.key
                    x: pane.inset
                    width: parent.width - pane.inset * 2
                    row: line.row
                    onOpened: thread => root.openThread(thread)
                    onAnswered: (thread, text) => hub.comment(thread, text)
                }
            }
        }
        Rows { objectName: "feed"; model: hub.feed; visible: root.open && !root.inThread }
        Rows { objectName: "talk"; model: hub.talk; visible: root.open && root.inThread }

        Label {
            anchors { horizontalCenter: parent.horizontalCenter; top: crown.bottom; topMargin: 40 }
            visible: root.open && !root.inThread && hub.feed.count === 0
            opacity: 0.6
            text: root.party.read ? qsTr("The coordinator is making a plan. Its first update shows up here.") : qsTr("Opening…")
        }

        RowLayout {
            id: foot
            visible: root.open
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: pane.inset; rightMargin: pane.inset; bottomMargin: 16 }
            spacing: 8
            Field {
                id: box
                objectName: "box"
                Layout.fillWidth: true
                placeholder: root.inThread ? qsTr("Comment in this thread") : qsTr("Message the coordinator")
                onSent: root.send()
            }
            Filled {
                objectName: "send"
                Layout.alignment: Qt.AlignBottom
                text: qsTr("Send")
                enabled: box.text.trim() !== ""
                onClicked: root.send()
            }
        }
    }

    Menu {
        id: manage
        objectName: "manage"
        background: MenuPanel {}
        onClosed: root.takeFocus()
        MenuItem { text: qsTr("Add to the goal…"); onTriggered: root.extendAsked() }
        MenuItem { text: qsTr("Open its project"); onTriggered: root.projectAsked(root.party.projectId) }
        MenuItem {
            text: root.going ? qsTr("Stop the party…") : qsTr("Resume the party")
            onTriggered: root.going ? root.askStop() : hub.resume()
        }
        Menu {
            id: sizes
            title: qsTr("Agents at once")
            background: MenuPanel {}
            Repeater {
                model: [1, 2, 3, 4, 6, 8, 12]
                delegate: MenuItem {
                    required property int modelData
                    text: Number(modelData).toLocaleString(Qt.locale(), "f", 0)
                    checkable: true
                    checked: root.party.maxAgents === modelData
                    onTriggered: hub.setMaxAgents(modelData)
                }
            }
        }
        MenuItem {
            text: qsTr("Delete the party…")
            onTriggered: root.askFirst(qsTr("Delete this party?"), qsTr("%1 is deleted for good, with its posts and transcripts. The project and any work already merged stay.").arg(root.party.title),
                                       qsTr("Delete"), () => hub.removeParty())
        }
    }
    Menu {
        id: member
        property var who: ({})
        function openFor(agent) { who = agent; popup() }
        background: MenuPanel {}
        onClosed: root.takeFocus()
        MenuItem { text: qsTr("Open its thread"); enabled: !!member.who.thread; onTriggered: root.openThread(member.who.thread) }
        MenuItem {
            text: qsTr("Stop this agent…")
            enabled: member.who.busy === true || member.who.status === "waiting" || member.who.status === "queued" || member.who.status === "stuck"
            onTriggered: {
                const id = member.who.id
                root.askFirst(qsTr("Stop %1?").arg(member.who.name), qsTr("Its work so far stays, and the coordinator is told."), qsTr("Stop"), () => hub.stopAgent(id))
            }
        }
    }
}
