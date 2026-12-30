import QtQuick
import qs.Commons
import "Logic.js" as Logic

// Lending: which monitors this computer shares, and how.
Column {
  id: root

  property var view
  property string openId: ""

  readonly property var monitors: view.status.lend.monitors
  readonly property var known: view.status.lend.known
  readonly property string shownId: {
    if (openId === "-") return ""
    if (monitors.some(function(m) { return m.id === openId })) return openId
    return monitors.length > 0 ? monitors[0].id : ""
  }

  spacing: Style.space(8)

  Label {
    view: root.view
    width: parent.width
    visible: root.monitors.length === 0
    text: view.t("lend.noMonitors")
  }

  Label {
    view: root.view
    width: parent.width
    visible: root.monitors.length > 0 && !root.monitors.some(function(m) { return m.lent })
    text: view.t("lend.nothing")
  }

  Repeater {
    // Counted, so a new reading updates the rows instead of rebuilding them.
    model: root.monitors.length

    Column {
      id: entry
      required property int index
      readonly property var modelData: root.monitors[index] || Logic.monitor({})
      readonly property bool open: root.shownId === modelData.id
      readonly property bool used: modelData.used_by !== ""

      function choose(key, value) { root.view.backend.choose("lend", modelData.id, key, value) }

      width: root.width
      spacing: Style.space(2)

      MonitorRow {
        view: root.view
        navKey: "lend:" + entry.modelData.id
        width: parent.width
        title: entry.modelData.name
        summary: entry.used ? view.t("lend.usedBy").arg(entry.modelData.used_by)
                            : view.t(entry.modelData.lent ? "lend.lent" : "lend.notLent")
        alert: entry.used
        open: entry.open
        onActivated: root.openId = entry.open ? "-" : entry.modelData.id
      }

      ActionRow {
        view: root.view
        navKey: "lend:" + entry.modelData.id + ":reclaim"
        width: parent.width
        visible: entry.used
        primary: true
        text: view.t("lend.reclaim")
        onActivated: root.view.backend.run(["reclaim", entry.modelData.id])
      }

      SwitchRow {
        view: root.view
        navKey: "lend:" + entry.modelData.id + ":lent"
        width: parent.width
        visible: entry.open
        text: view.t("lend.lendScreen")
        checked: entry.modelData.lent
        onToggled: entry.choose("lent", entry.modelData.lent ? "no" : "yes")
      }

      SwitchRow {
        view: root.view
        navKey: "lend:" + entry.modelData.id + ":allow"
        width: parent.width
        visible: entry.open && entry.modelData.lent
        text: view.t("lend.allowChanges")
        checked: entry.modelData.allow_changes
        onToggled: entry.choose("allow_changes", entry.modelData.allow_changes ? "no" : "yes")
      }

      ScreenSettings {
        view: root.view
        width: parent.width
        visible: entry.open && entry.modelData.lent
        monitor: entry.modelData
        keyPrefix: "lend:" + entry.modelData.id
        onChosen: function(key, v) { entry.choose(key, v) }
      }
    }
  }

  // ── Computers accepted before ────────────────────────────────────────────
  Column {
    width: parent.width
    spacing: Style.space(6)
    visible: root.known.length > 0

    Label { view: root.view; width: parent.width; text: view.t("lend.known"); font.bold: true }
    Label {
      view: root.view
      width: parent.width
      text: view.t("lend.forgetDetail")
      font.pixelSize: Style.font.bodySmall
      dim: true
    }

    Repeater {
      model: root.known.length

      // Forgetting takes a second press; leaving the row withdraws the first.
      ActionRow {
        required property int index
        readonly property var computer: root.known[index] || { id: "", name: "" }
        property string armedId: ""
        property double armedAt: 0
        readonly property bool armed: armedId === computer.id

        view: root.view
        navKey: "known:" + computer.id
        width: root.width
        primary: armed
        text: view.t(armed ? "lend.forgetConfirm" : "more.forget").arg(computer.name)
        onHasCursorChanged: if (!hasCursor) armedId = ""
        onActivated: {
          if (!armed) {
            armedId = computer.id
            armedAt = Date.now()
          } else if (Date.now() - armedAt > Application.styleHints.mouseDoubleClickInterval) {
            // Sooner than that it is a double click, not a confirmation.
            armedId = ""
            root.view.backend.run(["revoke", computer.id])
          }
        }
      }
    }
  }
}
