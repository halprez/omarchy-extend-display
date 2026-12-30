import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Logic.js" as Logic

// Borrowing: pick the other computer, arrange its screens, connect.
Column {
  id: root

  property var view
  property string openId: ""
  property bool choosingHost: false

  readonly property var use: view.status.use
  readonly property var server: use.server
  readonly property var monitors: Logic.ranked(use.monitors)
  readonly property bool idle: use.state === "idle"
  readonly property var chosen: monitors.filter(function(m) { return m.selected })
  readonly property string shownId: {
    if (openId === "-") return ""
    if (monitors.some(function(m) { return m.id === openId })) return openId
    return monitors.length > 0 ? monitors[0].id : ""
  }
  readonly property bool reading: ["server", "refresh"].indexOf(view.backend.busyCommand) >= 0
  readonly property int phase: Logic.PHASES.indexOf(use.phase)

  spacing: Style.space(8)

  function summary(m) {
    if (m.holder !== "") return view.t("use.inUse").arg(m.holder)
    var size = m.settings.resolution[0] + " \u00d7 " + m.settings.resolution[1]
    var turn = m.settings.rotation !== 0 ? " \u00b7 " + m.settings.rotation + "\u00b0" : ""
    var where = m.selected ? view.t("side." + m.side) : view.t("use.notChosen")
    return where + " \u00b7 " + size + turn
  }

  // ── The other computer ───────────────────────────────────────────────────
  ActionRow {
    view: root.view
    navKey: "server"
    width: parent.width
    visible: root.server !== null && root.idle
    text: root.server ? view.t("use.server").arg(root.server.name) : ""
    onActivated: root.choosingHost = !root.choosingHost
  }

  Label {
    view: root.view
    width: parent.width
    visible: root.server === null
    text: root.use.hosts.length > 0 ? view.t("use.noServer") : view.t("use.noHosts")
  }

  Repeater {
    model: root.server === null || (root.choosingHost && root.idle) ? root.use.hosts : []
    ActionRow {
      required property var modelData
      view: root.view
      navKey: "host:" + modelData
      width: root.width
      primary: root.server !== null && root.server.host === modelData
      text: modelData
      onActivated: {
        root.choosingHost = false
        root.view.backend.run(["server", modelData])
      }
    }
  }

  ActionRow {
    view: root.view
    navKey: "other"
    width: parent.width
    visible: root.idle
    text: view.t("use.otherHost")
    onActivated: root.view.backend.setup(["choose"])
  }

  Label {
    view: root.view
    width: parent.width
    visible: root.reading
    text: view.t("use.reading")
    dim: true
  }

  Label {
    view: root.view
    width: parent.width
    visible: root.view.backend.offerStale && !root.reading
    text: view.t("use.stale")
    dim: true
  }

  Label {
    view: root.view
    width: parent.width
    // Only once an offer could be read.
    visible: root.server !== null && root.monitors.length === 0 && !root.reading
             && (root.view.error === null || root.view.error.code === "reclaimed")
             && root.view.missing.indexOf("plugin") < 0 && root.view.missing.indexOf("ssh") < 0
    text: root.server ? view.t("use.nothingLent").arg(root.server.name) : ""
  }

  Card {
    view: root.view
    visible: root.use.slow_link && root.server !== null
    Label { view: root.view; width: parent.width; text: view.t("use.slowLink") }
  }

  // ── Arrangement ──────────────────────────────────────────────────────────
  Drawing {
    view: root.view
    width: parent.width
    visible: root.monitors.length > 0
    own: root.use.own
    monitors: root.use.monitors
    current: root.shownId
    onPicked: function(id) { root.openId = id }
  }

  // ── Main action and progress ─────────────────────────────────────────────
  Column {
    width: parent.width
    spacing: Style.space(6)
    visible: root.use.state === "connecting" && root.phase >= 0

    Label {
      view: root.view
      width: parent.width
      text: root.phase >= 0 ? view.t("phase." + root.use.phase).arg(root.server ? root.server.name : "") : ""
    }
    Row {
      width: parent.width
      spacing: Style.space(4)
      Repeater {
        model: Logic.PHASES.length
        Rectangle {
          required property int index
          width: (root.width - Style.space(4) * 3) / 4
          height: Style.space(3)
          color: index <= root.phase ? Commons.Color.accent : Util.alpha(root.view.foreground, 0.2)
        }
      }
    }
  }

  // ── What the other computer may do ───────────────────────────────────────
  Column {
    width: parent.width
    spacing: Style.space(4)
    visible: root.server !== null && root.idle && root.monitors.length > 0

    SwitchRow {
      view: root.view
      navKey: "input"
      width: parent.width
      text: root.server ? view.t("use.input").arg(root.server.name) : ""
      checked: root.use.input
      onToggled: root.view.backend.chooseInput(!root.use.input)
    }

    Label {
      view: root.view
      width: parent.width
      leftPadding: Style.space(10)
      rightPadding: Style.space(10)
      text: root.server ? view.t(root.use.input ? "use.trust" : "use.trustViewOnly").arg(root.server.name) : ""
      font.pixelSize: Style.font.bodySmall
      dim: true
    }
  }

  ActionRow {
    view: root.view
    navKey: "main"
    width: parent.width
    visible: root.monitors.length > 0 || !root.idle
    primary: true
    enabled: root.use.phase !== "cleaning"
             && (!root.idle || (root.chosen.length > 0 && root.view.missing.length === 0))
    text: {
      if (root.use.phase === "cleaning") return view.t("use.disconnecting")
      if (root.use.state === "connecting") return view.t("use.cancel")
      if (root.use.state === "active") return view.t("use.disconnect")
      return root.chosen.length > 0 ? view.t("use.connect") : view.t("use.chooseFirst")
    }
    onActivated: root.view.backend.run([root.idle ? "connect" : "disconnect"])
  }

  Label {
    view: root.view
    width: parent.width
    visible: root.use.phase === "active" && root.monitors.length > 0
    text: view.t("use.lockedWhileConnected")
    font.pixelSize: Style.font.bodySmall
    dim: true
  }

  // ── Screens ──────────────────────────────────────────────────────────────
  Repeater {
    // Counted, so a new reading updates the rows instead of rebuilding them.
    model: root.monitors.length

    Column {
      id: entry
      required property int index
      readonly property var modelData: root.monitors[index] || Logic.monitor({})
      readonly property bool open: root.idle && root.shownId === modelData.id
      readonly property bool locked: !modelData.allow_changes

      // Acting on a screen pins its card, which may move in the list.
      function choose(key, value) {
        root.openId = modelData.id
        root.view.backend.choose("use", modelData.id, key, value)
      }

      width: root.width
      spacing: Style.space(2)

      MonitorRow {
        view: root.view
        navKey: "use:" + entry.modelData.id
        width: parent.width
        title: (entry.index + 1) + "  " + entry.modelData.name
        summary: root.summary(entry.modelData)
        alert: entry.modelData.holder !== ""
        open: entry.open
        onActivated: root.openId = entry.open ? "-" : entry.modelData.id
      }

      SwitchRow {
        view: root.view
        navKey: "use:" + entry.modelData.id + ":selected"
        width: parent.width
        visible: entry.open
        text: view.t("use.useScreen")
        checked: entry.modelData.selected
        onToggled: entry.choose("selected", entry.modelData.selected ? "no" : "yes")
      }

      StepRow {
        view: root.view
        navKey: "use:" + entry.modelData.id + ":side"
        width: parent.width
        visible: entry.open
        label: view.t("setting.side")
        value: entry.modelData.side
        options: Logic.SIDES.map(function(s) { return { value: s, label: root.view.t("side." + s) } })
        onChosen: function(v) { entry.choose("side", v) }
        onRestored: entry.choose("side", "default")
      }

      StepRow {
        view: root.view
        navKey: "use:" + entry.modelData.id + ":order"
        width: parent.width
        visible: entry.open && entry.modelData.selected && root.chosen.length > 1
        label: view.t("setting.order")
        value: String(entry.index)
        options: root.chosen.map(function(m, i) {
          return { value: String(i), label: i === 0 ? root.view.t("order.first") : root.view.t("order.next").arg(i + 1) }
        })
        onChosen: function(v) { entry.choose("order", v) }
        onRestored: entry.choose("order", "default")
      }

      Label {
        view: root.view
        width: parent.width
        visible: entry.open && entry.locked
        leftPadding: Style.space(10)
        text: root.server ? view.t("use.locked").arg(root.server.name) : ""
        font.pixelSize: Style.font.bodySmall
        dim: true
      }

      ScreenSettings {
        view: root.view
        width: parent.width
        visible: entry.open
        monitor: entry.modelData
        keyPrefix: "use:" + entry.modelData.id
        locked: entry.locked
        onChosen: function(key, v) { entry.choose(key, v) }
      }
    }
  }

  ActionRow {
    view: root.view
    navKey: "refresh"
    width: parent.width
    visible: root.server !== null && root.idle
    text: view.t("use.refresh")
    onActivated: root.view.backend.run(["refresh"])
  }
}
