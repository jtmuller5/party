import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A new party: its goal, the project it is for, and who comes along. Its models are the
// last party's, which the server fills in.
Sheet {
    id: root
    objectName: "throwSheet"
    property bool rightToLeft: false
    property string project: ""
    property var ticked: null // who was picked by hand; null until then
    property var usual: []    // who comes along otherwise
    property int atOnce: 4
    readonly property bool cramped: !!parent && parent.height < 660
    property bool sized: false
    readonly property var crew: ticked ?? usual
    property string wrong: ""
    Say { id: say }

    function start(projectId, agent) {
        project = projectId
        wrong = ""
        sized = false
        ticked = agent ? [agent] : null
        hub.readDefaults()
        settle()
        open()
        goal.area.forceActiveFocus()
    }
    function settle() {
        usual = hub.crewFor(project)
        if (!sized)
            atOnce = hub.usualAgents()
    }
    function toggle(id) { ticked = crew.includes(id) ? crew.filter(x => x !== id) : crew.concat([id]) }
    function go() {
        if (goal.text.trim() === "" || hub.throwing)
            return
        wrong = ""
        hub.throwParty(goal.text, project, crew, atOnce)
    }
    function places() {
        return [{ key: "", title: qsTr("New project") }].concat(Array.from({ length: hub.projects.count }, (x, i) => hub.projects.data(hub.projects.index(i, 0), Qt.UserRole)))
    }

    width: Math.min(620, parent ? parent.width - 40 : 620)
    Connections {
        target: hub
        function onDefaultsChanged() { root.settle() }
        function onThrown(id) { goal.put(""); root.close() }
        function onProblem(why) { if (root.opened) root.wrong = why }
    }

    component Heading: Label { Layout.topMargin: 6; font.pixelSize: 12; font.bold: true; opacity: 0.6 }

    contentItem: ColumnLayout {
        spacing: 8
        LayoutMirroring.enabled: root.rightToLeft
        LayoutMirroring.childrenInherit: true
        Label { text: qsTr("Throw a party"); font.pixelSize: 18; font.bold: true }
        Heading { text: qsTr("Goal") }
        Field {
            id: goal
            objectName: "goal"
            Layout.fillWidth: true
            least: root.cramped ? 40 : 84
            most: root.cramped ? 60 : 180
            sends: false
            placeholder: qsTr("Find out why the app starts slowly, and fix what is worth fixing.")
            onSent: root.go()
        }
        Heading { text: qsTr("Project") }
        ComboBox {
            id: where
            objectName: "where"
            Layout.fillWidth: true
            textRole: "title"
            valueRole: "key"
            onActivated: { root.project = currentValue; root.settle() }
            Connections {
                target: root
                function onAboutToShow() {
                    where.model = root.places()
                    where.currentIndex = Math.max(0, where.indexOfValue(root.project))
                }
            }
        }
        Heading { visible: hub.agents.count > 0; text: qsTr("Your agents who come along") }
        ScrollView {
            id: crewView
            visible: hub.agents.count > 0
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(picks.implicitHeight, root.cramped ? 74 : 150)
            contentWidth: availableWidth
            clip: true
            Flow {
                id: picks
                width: crewView.availableWidth
                topPadding: 1
                bottomPadding: 1
                spacing: 6
                Repeater {
                    model: hub.agents
                    delegate: Quiet {
                        required property var row
                        objectName: "pick-" + row.key
                        on: root.crew.includes(row.key)
                        text: row.title + " · " + say.role(row.role)
                        onClicked: root.toggle(row.key)
                    }
                }
            }
        }
        Heading { text: qsTr("Agents at once") }
        Row {
            spacing: 6
            Repeater {
                model: [1, 2, 3, 4, 6, 8, 12]
                delegate: Quiet {
                    required property int modelData
                    text: Number(modelData).toLocaleString(Qt.locale(), "f", 0)
                    on: root.atOnce === modelData
                    onClicked: { root.atOnce = modelData; root.sized = true }
                }
            }
        }
        Label { Layout.fillWidth: true; wrapMode: Text.Wrap; font.pixelSize: 12; opacity: 0.6; text: qsTr("Models are the ones your last party used. The coordinator makes more agents when it needs them.") }
        Label { Layout.fillWidth: true; visible: text !== ""; wrapMode: Text.Wrap; textFormat: Text.PlainText; color: theme.colors.red ?? "red"; text: root.wrong }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 8
            Quiet { text: qsTr("Cancel"); onClicked: root.close() }
            Filled { objectName: "throwGo"; text: hub.throwing ? qsTr("Throwing…") : qsTr("Throw"); enabled: goal.text.trim() !== "" && !hub.throwing; onClicked: root.go() }
        }
    }
}
