import QtQuick

// The server's codes, in words.
QtObject {
    function role(r) {
        return ({ coordinator: qsTr("Coordinator"), engineer: qsTr("Engineer"), researcher: qsTr("Researcher"), verifier: qsTr("Verifier"),
                  checker: qsTr("Checker"), user: qsTr("You"), party: qsTr("Party") })[r] ?? r ?? ""
    }
    function state(row) {
        return ({ asks: qsTr("%Ln questions", "", row.count), working: qsTr("%Ln working", "", row.count), stalled: qsTr("Stalled"), done: qsTr("Done"),
                  stopped: qsTr("Stopped"), review: qsTr("Under review"), coordinating: qsTr("Coordinating"), running: qsTr("Running") })[row.state] ?? row.state ?? ""
    }
    function status(s) {
        return ({ idle: qsTr("Nothing to do yet"), queued: qsTr("Queued"), starting: qsTr("Starting"), working: qsTr("Working"), checking: qsTr("Being checked"),
                  waiting: qsTr("Waiting"), done: qsTr("Done"), failed: qsTr("Failed"), stuck: qsTr("Stuck"), stopped: qsTr("Stopped") })[s] ?? s ?? ""
    }
    function check(c) {
        return ({ ok: qsTr("Check OK"), flag: qsTr("Flagged"), unclear: qsTr("Check unclear") })[c] ?? ""
    }
    function heading(h) {
        return ({ waiting: qsTr("Waiting for you"), running: qsTr("Running"), over: qsTr("Finished") })[h] ?? ""
    }
    function event(e) {
        return ({ crash: qsTr("Party crashed"), review: qsTr("The critics are done"), fire: qsTr("New coordinator"), model: qsTr("Model changed") })[e] ?? ""
    }
    function when(seconds) {
        if (!seconds)
            return ""
        const at = new Date(seconds * 1000)
        return at.toDateString() === new Date().toDateString() ? at.toLocaleTimeString(Qt.locale(), Locale.ShortFormat)
             : at.toLocaleDateString(Qt.locale(), "d MMM")
    }
}
