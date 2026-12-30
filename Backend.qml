import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import "Logic.js" as Logic

// The only door to the plugin's command: reads its status and queues orders,
// always as argument lists.
Item {
  id: root

  property bool panelOpen: false
  // A status object to show instead of the real one, to look at each state.
  property var sample: null

  property var status: Logic.emptyStatus()
  property bool loaded: false
  property bool unreadable: false
  property string commandError: ""
  property var queue: []
  property var current: null
  readonly property string busyCommand: current ? current[0] : ""

  readonly property string script: localPath("bin/extend-display")
  readonly property string setupScript: localPath("bin/extend-display-setup")
  property string _raw: ""
  property int _exitCode: 0

  function localPath(relative) {
    return decodeURIComponent(String(Qt.resolvedUrl(relative)).replace(/^file:\/\//, ""))
  }

  onSampleChanged: if (sample) {
    status = Logic.normalize(sample)
    loaded = true
  }

  function refresh() {
    if (!sample && !statusProc.running) statusProc.running = true
  }

  function run(args) {
    commandError = ""
    if (sample) return
    queue = queue.concat([args])
    next()
  }

  function next() {
    if (current || queue.length === 0) return
    current = queue[0]
    queue = queue.slice(1)
    _exitCode = -1
    commandProc.command = [script].concat(current)
    commandProc.running = true
  }

  function finish() {
    if (!current || commandProc.running) return
    if (_exitCode !== 0) commandError = Logic.errorCode(errors.text)
    current = null
    if (queue.length > 0) next()
    else refresh()
  }

  // Shows a choice at once; the next status confirms or corrects it.
  function preview(section, id, change) {
    var copy = Util.cloneJson(status)
    copy[section].monitors.forEach(function(m) { if (m.id === id) change(m) })
    status = copy
    _raw = ""
  }

  function choose(command, monitor, key, value) {
    preview(command, monitor, function(m) {
      if (value === "default") return
      if (key === "selected" || key === "lent" || key === "allow_changes") m[key] = value === "yes"
      else if (key === "side") m.side = value
      else if (key === "order") m.order = Number(value)
      else if (key === "resolution") m.settings.resolution = value.split("x").map(Number)
      else m.settings[key] = Number(value)
    })
    run([command, monitor, key, value])
  }

  function setup(extra) {
    // The launcher hands its arguments to a shell, so the path is quoted.
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation",
                             Util.shellQuote(setupScript)].concat(extra || []))
  }

  Process {
    id: statusProc
    command: [root.script, "status", "--json"]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        // An order still on its way would be undone on screen by this reading.
        if (root.sample || root.current) return
        var raw = String(text).trim()
        var parsed = null
        try { parsed = JSON.parse(raw) } catch (e) {}
        root.unreadable = !parsed
        if (!parsed || raw === root._raw) return
        root._raw = raw
        root.status = Logic.normalize(parsed)
        root.loaded = true
      }
    }
  }

  Process {
    id: commandProc
    stderr: StdioCollector { id: errors; waitForEnd: true }
    onExited: function(exitCode) { root._exitCode = exitCode }
    onRunningChanged: if (!running) Qt.callLater(root.finish)
  }

  Timer {
    interval: Logic.pollInterval(root.status, root.panelOpen)
    running: !root.sample
    repeat: true
    triggeredOnStart: true
    onTriggered: root.refresh()
  }
}
