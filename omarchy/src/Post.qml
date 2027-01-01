import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// One row of a party's feed, or of a thread's talk.
Item {
    id: root
    required property var row
    property bool whole: false // all of a long post
    signal opened(var thread)
    signal answered(var thread, string text)
    readonly property bool question: row.kind === "question"
    readonly property bool update: row.kind === "update"
    readonly property bool thread: row.kind === "thread"
    readonly property bool flag: row.kind === "flag" || row.check === "flag"
    readonly property bool mine: row.role === "user"
    readonly property color warn: theme.colors.yellow ?? "orange"
    Say { id: say }

    implicitHeight: card.implicitHeight + 10

    Rectangle {
        id: card
        anchors { left: parent.left; right: parent.right }
        implicitHeight: content.implicitHeight + 26
        radius: theme.radius
        color: root.question ? Qt.alpha(root.warn, 0.12) : root.mine ? Qt.alpha(theme.accent, 0.16)
             : Qt.alpha(theme.foreground, mouse.containsMouse ? 0.08 : root.row.pinned ? 0.07 : 0.04)
        border.color: root.question ? Qt.alpha(root.warn, 0.6) : root.row.pinned ? Qt.alpha(theme.accent, 0.5) : "transparent"

        MouseArea {
            id: mouse
            anchors.fill: parent
            enabled: root.thread
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.opened(root.row.thread)
        }

        ColumnLayout {
            id: content
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 13 }
            spacing: 6

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Mark { visible: root.row.busy === true; busy: true }
                Label {
                    text: root.mine ? qsTr("You") : root.row.role === "coordinator" ? say.role("coordinator") : root.row.who
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    Layout.maximumWidth: content.width * 0.45
                    font.pixelSize: 13
                    font.bold: true
                }
                Label {
                    visible: text !== ""
                    text: root.question ? (root.row.blocking ? qsTr("Waits for your answer") : qsTr("Asks you, and works on"))
                        : root.update ? say.event(root.row.event)
                        : root.thread && root.row.status ? say.status(root.row.status) : ""
                    font.pixelSize: 12
                    color: root.question ? root.warn : theme.foreground
                    opacity: root.question ? 1 : 0.6
                }
                Label {
                    visible: text !== ""
                    text: root.row.kind === "flag" ? say.check("flag") : say.check(root.row.check)
                    font.pixelSize: 12
                    color: root.flag ? root.warn : theme.foreground
                    opacity: root.flag ? 1 : 0.6
                }
                Item { Layout.fillWidth: true }
                Label {
                    visible: root.row.pinned === true
                    text: qsTr("Latest word")
                    font.pixelSize: 11
                    color: theme.accent
                }
                Label { text: say.when(root.row.at); font.pixelSize: 11; opacity: 0.5 }
            }
            Label {
                Layout.fillWidth: true
                visible: text !== "" && (root.question || root.update)
                text: root.row.title ?? ""
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.pixelSize: 15
                font.bold: true
            }
            Item {
                id: fold
                readonly property bool long: root.update && !root.row.pinned && words.implicitHeight > 110
                Layout.fillWidth: true
                Layout.preferredHeight: long && !root.whole ? 84 : words.implicitHeight
                visible: words.text !== ""
                clip: true
                Words {
                    id: words
                    width: parent.width
                    text: root.row.text ?? ""
                    // A post of the feed opens wherever it is clicked.
                    enabled: !root.thread
                }
            }
            Quiet {
                visible: fold.long
                text: root.whole ? qsTr("Show less") : qsTr("Read all")
                onClicked: root.whole = !root.whole
            }
            Label {
                visible: root.thread && root.row.comments > 0
                text: visible ? qsTr("%Ln comments", "", root.row.comments) : ""
                font.pixelSize: 12
                color: theme.accent
            }
            Flow {
                Layout.fillWidth: true
                visible: root.question
                spacing: 8
                Repeater {
                    model: root.question ? root.row.options : []
                    delegate: Quiet {
                        required property string modelData
                        objectName: "option-" + modelData
                        width: Math.min(implicitWidth, content.width)
                        text: modelData
                        onClicked: root.answered(root.row.thread, modelData)
                    }
                }
                Quiet {
                    visible: root.question
                    text: qsTr("Open the thread")
                    onClicked: root.opened(root.row.thread)
                }
            }
            RowLayout {
                visible: root.question
                Layout.fillWidth: true
                spacing: 8
                Field {
                    id: own
                    objectName: "answer"
                    Layout.fillWidth: true
                    placeholder: qsTr("Or answer in your own words")
                    onSent: answer.clicked()
                }
                Filled {
                    id: answer
                    text: qsTr("Answer")
                    enabled: own.text.trim() !== ""
                    onClicked: {
                        const words = own.text
                        if (words.trim() === "")
                            return
                        own.put("")
                        root.answered(root.row.thread, words)
                    }
                }
            }
        }
    }
}
