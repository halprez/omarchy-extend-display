import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Logic.js" as Logic

Panel {
  id: root
  moduleName: "halprez.extend-display"
  ipcTarget: "halprez.extend-display"

  property alias sample: helper.sample

  readonly property string useState: helper.status.use.state
  readonly property var request: helper.status.lend.request
  readonly property color accent: Commons.Color.accent

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  Commons.Translations { id: catalog; directory: Qt.resolvedUrl("i18n") }

  Backend {
    id: helper
    panelOpen: root.opened
    // A failure from before the shell started is not news.
    onLoadedChanged: root.failureSeen = root.failure !== null
  }

  // Why the last connection failed or was cut, until the panel is opened.
  readonly property var failure: {
    if (helper.commandError !== "") return { code: helper.commandError, field: "", holder: "" }
    return useState === "idle" ? helper.status.use.error : null
  }
  property bool failureSeen: false
  readonly property bool failed: failure !== null && !failureSeen

  onUseStateChanged: if (useState !== "idle") failureSeen = false
  onFailureChanged: if (opened) failureSeen = true

  function tooltip() {
    if (request) return catalog.t("tooltip.request").arg(Logic.plain(request.name))
    var server = helper.status.use.server
    var name = server ? Logic.plain(server.name) : ""
    if (helper.status.use.phase === "cleaning") return catalog.t("tooltip.disconnecting").arg(name)
    if (useState === "active") return catalog.t("tooltip.active").arg(name)
    if (useState === "connecting") return catalog.t("tooltip.connecting").arg(name)
    if (failed)
      return catalog.t("tooltip.failed") + "\n" + Logic.wrap(Logic.plain(Logic.errorText(catalog, failure, helper.status.use.monitors)), 60)
    return catalog.t("tooltip.idle")
  }

  function connectOrDisconnect() {
    var use = helper.status.use
    var unchosen = !use.server || !use.monitors.some(function(m) { return m.selected })
    if (helper.loaded && use.state === "idle" && unchosen) {
      open()
      return
    }
    failureSeen = false
    helper.run(["toggle"])
  }

  onOpenedChanged: {
    helper.offerWanted = false
    if (!opened) return
    failureSeen = true
    helper.refresh()
    helper.readOffer()
    if (panel.loadedContent) panel.loadedContent.reset()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    // Screens, screens with a share mark once in use.
    text: String.fromCodePoint(root.useState === "active" ? 0xF1483 : 0xF037A)
    foreground: root.useState === "active" ? root.accent : root.barForeground
    active: root.request !== null
    useActiveColor: true
    dimmed: root.useState === "connecting"
    slotSize: Style.bar.statusSlot
    tooltipText: root.tooltip()
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) root.connectOrDisconnect()
      else root.toggle()
    }
  }

  // A hollow dot while connecting, a filled one while somebody waits for an answer.
  Rectangle {
    readonly property bool asking: root.request !== null
    visible: asking || root.useState === "connecting"
    width: Style.space(6)
    height: width
    radius: width / 2
    anchors.right: button.right
    anchors.top: button.top
    anchors.topMargin: Style.space(3)
    color: asking ? button.activeColor : "transparent"
    border.width: asking ? 0 : Math.max(1, Style.space(1))
    border.color: root.accent
  }

  // The last connection did not work.
  Text {
    visible: root.failed && root.request === null && root.useState === "idle"
    anchors.right: button.right
    anchors.top: button.top
    textFormat: Text.PlainText
    text: "!"
    color: Commons.Color.urgent
    font.family: root.bar ? root.bar.fontFamily : Style.font.family
    font.pixelSize: Style.font.caption
    font.bold: true
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(400))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(680))

    content: PanelKeyCatcher {
      id: keys
      implicitHeight: view.implicitHeight
      // While a field is being typed in, every key is its own.
      blocked: view.editor !== null
      function reset() {
        flick.contentY = 0
        view.reset()
        forceActiveFocus()
      }
      Component.onCompleted: Qt.callLater(reset)

      onMoveRequested: function(dx, dy) { view.move(dx, dy) }
      onActivateRequested: view.activate()
      onDeleteRequested: view.restore()
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }

      Flickable {
        id: flick
        anchors.fill: parent
        contentWidth: width
        contentHeight: view.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height

        PanelView {
          id: view
          width: flick.width
          backend: helper
          strings: catalog
          fontFamily: root.bar ? root.bar.fontFamily : Style.font.family
          onEditorChanged: if (editor === null) Qt.callLater(keys.forceActiveFocus)
          onReveal: function(item) {
            var top = item.mapToItem(view, 0, 0).y
            var limit = Math.max(0, flick.contentHeight - flick.height)
            if (top < flick.contentY) flick.contentY = top
            else if (top + item.height > flick.contentY + flick.height)
              flick.contentY = Math.min(limit, top + item.height - flick.height)
          }
        }
      }
    }
  }
}
