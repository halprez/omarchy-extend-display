import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Logic.js" as Logic

// Everything inside the panel. The keyboard walks the rows in reading order.
Column {
  id: root

  property var backend
  property var strings
  property string fontFamily: Style.font.family
  property string tab: "use"
  property string cursorKey: ""
  property Item editor: null  // the text field being typed in

  signal reveal(Item item)

  readonly property var status: backend.status
  readonly property color foreground: Commons.Color.popups.text
  readonly property color dimColor: Util.alpha(foreground, 0.68)
  readonly property color urgent: Commons.Color.urgent
  readonly property var request: status.lend.request
  // A computer that only lends needs no Sunshine.
  readonly property var missing: status.setup.missing.filter(function(m) {
    return tab === "use" || m !== "sunshine"
  })
  readonly property var error: {
    if (backend.commandError !== "") return { code: backend.commandError, field: "", holder: "" }
    return tab === "use" ? status.use.error : null
  }

  spacing: Style.space(10)

  function t(key) { return strings.t(key) }

  function number(value) {
    var decimals = value % 1 === 0 ? 0 : (value * 10 % 1 === 0 ? 1 : 2)
    return Commons.I18n.formatNumber(value, decimals)
  }

  // ── Keyboard ─────────────────────────────────────────────────────────────
  function stops(item, found) {
    for (var i = 0; i < item.children.length; i++) {
      var child = item.children[i]
      if (!child.visible) continue
      if (child.navStop === true) found.push(child)
      else if (child.navStop === undefined) stops(child, found)
    }
    return found
  }

  function currentStop(all) {
    for (var i = 0; i < all.length; i++) if (all[i].navKey === cursorKey) return i
    return -1
  }

  function move(dx, dy) {
    var all = stops(root, [])
    var at = currentStop(all)
    if (at < 0) {
      if (all.length > 0) cursorKey = all[0].navKey
      return
    }
    if (dx !== 0 && typeof all[at].step === "function") { all[at].step(dx); return }
    if (dx !== 0 && all[at].navKey.indexOf("tab:") === 0) { tab = dx > 0 ? "lend" : "use"; cursorKey = "tab:" + tab; return }
    var to = Math.max(0, Math.min(all.length - 1, at + (dy !== 0 ? dy : dx)))
    cursorKey = all[to].navKey
  }

  function activate() {
    var all = stops(root, [])
    var at = currentStop(all)
    if (at >= 0) all[at].activated()
  }

  function restore() {
    var all = stops(root, [])
    var at = currentStop(all)
    if (at >= 0 && typeof all[at].restored === "function") all[at].restored()
  }

  // What the panel shows first when it opens.
  function reset() {
    var lending = status.lend.monitors.some(function(m) { return m.used_by !== "" })
    if (status.use.state !== "idle") tab = "use"
    else if (lending) tab = "lend"
    cursorKey = request ? "request:no" : (missing.length > 0 ? "setup" : (tab === "use" ? "main" : "tab:lend"))
    Qt.callLater(settleCursor)
  }

  // The preferred row may not be on show, as with no computer chosen yet.
  function settleCursor() {
    var all = stops(root, [])
    if (all.length > 0 && currentStop(all) < 0) cursorKey = all[0].navKey
  }

  // By id: every status reading brings a new object for the same request.
  readonly property string requestId: request ? request.id : ""
  onRequestIdChanged: if (requestId !== "") cursorKey = "request:no"

  // ── Content ──────────────────────────────────────────────────────────────
  PanelHero {
    width: parent.width
    title: root.t("title")
    meta: {
      if (root.status.use.phase === "cleaning") return root.t("state.disconnecting")
      if (root.status.use.state === "active") return root.t("state.active")
      if (root.status.use.state === "connecting") return root.t("state.connecting")
      return root.t("state.idle")
    }
    foreground: root.foreground
    fontFamily: root.fontFamily
    iconComponent: Component {
      Label {
        view: root
        text: String.fromCodePoint(root.status.use.state === "active" ? 0xF1483 : 0xF037A)
        color: root.status.use.state === "active" ? Commons.Color.accent : root.foreground
        font.pixelSize: Style.font.display
      }
    }
  }

  Card {
    view: root
    visible: root.request !== null
    tone: root.urgent

    Label {
      view: root
      width: parent.width
      text: root.request ? root.t("request.question").arg(root.request.name) : ""
      font.bold: true
    }
    Label {
      view: root
      width: parent.width
      text: root.t("request.detail")
      dim: true
    }
    Row {
      width: parent.width
      spacing: Style.space(8)
      ActionRow {
        view: root
        navKey: "request:yes"
        width: (parent.width - parent.spacing) / 2
        text: root.t("request.yes")
        onActivated: root.backend.run(["answer", root.request.id, "yes"])
      }
      ActionRow {
        view: root
        navKey: "request:no"
        width: (parent.width - parent.spacing) / 2
        text: root.t("request.no")
        onActivated: root.backend.run(["answer", root.request.id, "no"])
      }
    }
  }

  Card {
    view: root
    visible: root.missing.length > 0
    tone: Commons.Color.accent

    Label { view: root; width: parent.width; text: root.t("setup.title"); font.bold: true }
    Repeater {
      model: root.missing
      Label {
        required property var modelData
        view: root
        width: parent.width
        text: "\u2022 " + root.t("setup.missing." + modelData)
      }
    }
    ActionRow {
      view: root
      navKey: "setup"
      width: parent.width
      primary: true
      text: root.t("setup.prepare")
      onActivated: root.backend.setup()
    }
  }

  Row {
    width: parent.width
    spacing: Style.space(8)
    Repeater {
      model: ["use", "lend"]
      ActionRow {
        required property var modelData
        view: root
        navKey: "tab:" + modelData
        width: (parent.width - parent.spacing) / 2
        primary: root.tab === modelData
        text: root.t("tab." + modelData)
        onActivated: root.tab = modelData
      }
    }
  }

  Card {
    view: root
    visible: root.error !== null
    tone: root.urgent
    Label {
      view: root
      width: parent.width
      text: root.error ? Logic.errorText(root.strings, root.error, root.status.use.monitors) : ""
    }
    ActionRow {
      view: root
      navKey: "prepare-error"
      width: parent.width
      // With something missing, the card above already offers it.
      visible: root.missing.length === 0 && root.error !== null && Logic.PREPARABLE.indexOf(root.error.code) >= 0
      text: root.t("setup.prepare")
      onActivated: root.backend.setup()
    }
  }

  Label {
    view: root
    width: parent.width
    visible: root.backend.unreadable
    color: root.urgent
    text: root.t("error.status")
  }

  UseTab {
    view: root
    width: parent.width
    visible: root.tab === "use"
  }

  LendTab {
    view: root
    width: parent.width
    visible: root.tab === "lend"
  }

  PanelSeparator { foreground: root.foreground }

  ConfirmRow {
    readonly property bool forgetting: root.backend.busyCommand === "forget"

    view: root
    navKey: "forget"
    width: parent.width
    visible: root.tab === "use" && root.status.use.server !== null && root.status.use.state === "idle"
    target: root.status.use.server ? root.status.use.server.host : ""
    idleText: root.status.use.server
              ? root.t(forgetting ? "more.forgetting" : "more.forget").arg(root.status.use.server.name) : ""
    confirmText: root.status.use.server ? root.t("more.forgetConfirm").arg(root.status.use.server.name) : ""
    onConfirmed: if (!forgetting) root.backend.run(["forget"])
  }

  Label {
    view: root
    width: parent.width
    visible: root.tab === "use" && root.backend.forgottenName !== ""
    text: root.t("more.forgotten").arg(root.backend.forgottenName)
    dim: true
  }

  ActionRow {
    view: root
    navKey: "remove"
    width: parent.width
    visible: root.status.use.state === "idle"
    text: root.t("more.remove")
    onActivated: root.backend.setup(["remove"])
  }

  Label {
    view: root
    width: parent.width
    horizontalAlignment: Text.AlignHCenter
    text: root.t("keys")
    font.pixelSize: Style.font.caption
    dim: true
  }
}
