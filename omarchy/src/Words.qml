import QtQuick

// Markdown to read, whose words can be selected and copied.
TextEdit {
    id: root
    readOnly: true
    selectByMouse: true
    activeFocusOnPress: true
    wrapMode: TextEdit.Wrap
    textFormat: TextEdit.MarkdownText
    color: theme.foreground
    selectionColor: theme.accent
    selectedTextColor: theme.accentForeground
    font.pixelSize: 14
    // Spacing the document counts as a change of its text.
    property bool spacing: false
    function space() {
        if (spacing)
            return
        spacing = true
        hub.space(textDocument)
        spacing = false
    }
    onTextChanged: space()
    onLinkActivated: link => {
        if (/^(https?|mailto):/i.test(link))
            Qt.openUrlExternally(link)
    }
    HoverHandler { cursorShape: root.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
}
