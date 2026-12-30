import QtQuick
import qs.Commons
import "Logic.js" as Logic

// Resolution, rotation, scale and frame rate, the same on both sides.
Column {
  id: root

  property var view
  property var monitor
  property string keyPrefix: ""
  property bool locked: false

  signal chosen(string key, string value)

  spacing: Style.space(2)

  StepRow {
    view: root.view
    navKey: root.keyPrefix + ":resolution"
    width: parent.width
    locked: root.locked
    label: view.t("setting.resolution")
    value: root.monitor.settings.resolution[0] + "x" + root.monitor.settings.resolution[1]
    options: Logic.resolutions(root.monitor).map(function(r) {
      return { value: r.value, label: r.width + " \u00d7 " + r.height }
    })
    onChosen: function(v) { root.chosen("resolution", v) }
    onRestored: root.chosen("resolution", "default")
  }

  SizeRow {
    view: root.view
    navKey: root.keyPrefix + ":size"
    width: parent.width
    visible: !root.locked
    turned: root.monitor.settings.rotation % 180 !== 0
    onChosen: function(v) { root.chosen("resolution", v) }
  }

  StepRow {
    view: root.view
    navKey: root.keyPrefix + ":rotation"
    width: parent.width
    locked: root.locked
    label: view.t("setting.rotation")
    value: String(root.monitor.settings.rotation)
    options: Logic.ROTATIONS.map(function(r) { return { value: String(r), label: r + "\u00b0" } })
    onChosen: function(v) { root.chosen("rotation", v) }
    onRestored: root.chosen("rotation", "default")
  }

  StepRow {
    view: root.view
    navKey: root.keyPrefix + ":scale"
    width: parent.width
    locked: root.locked
    label: view.t("setting.scale")
    value: String(root.monitor.settings.scale)
    options: Logic.SCALES.map(function(s) { return { value: String(s), label: root.view.number(s) + "\u00d7" } })
    onChosen: function(v) { root.chosen("scale", v) }
    onRestored: root.chosen("scale", "default")
  }

  StepRow {
    view: root.view
    navKey: root.keyPrefix + ":fps"
    width: parent.width
    locked: root.locked
    label: view.t("setting.fps")
    value: String(root.monitor.settings.fps)
    options: root.monitor.fps_options.map(function(f) { return { value: String(f), label: f + " fps" } })
    onChosen: function(v) { root.chosen("fps", v) }
    onRestored: root.chosen("fps", "default")
  }
}
