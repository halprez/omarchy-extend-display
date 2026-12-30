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
  // A later reading that works takes back the failure of an earlier one.
  property bool _readingFailed: false
  // The offer on screen is the last one read: asking again did not work.
  property bool offerStale: false
  // The computer just forgotten, until the next order.
  property string forgottenName: ""
  property var queue: []  // [{ args, quiet }]
  property var current: null
  readonly property string busyCommand: current ? current.args[0] : ""
  property bool offerWanted: false
  // A reading launched before an order ended is read again, and dropped when
  // the order changed what it says.
  property bool _again: false
  property bool _discard: false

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

  onLoadedChanged: askOffer()

  function refresh() {
    if (sample || statusProc.running) return
    _again = false
    _discard = false
    statusProc.running = true
  }

  function run(args) {
    commandError = ""
    offerStale = false
    forgottenName = ""
    enqueue(args, false)
  }

  function enqueue(args, quiet) {
    if (sample) return
    queue = queue.concat([{ args: args, quiet: quiet }])
    next()
  }

  // Reads the lender's offer again, without complaining over the one on screen.
  function readOffer() {
    offerWanted = true
    askOffer()
  }

  function askOffer() {
    if (!offerWanted || !loaded) return
    offerWanted = false
    var reading = (current ? [current] : []).concat(queue).some(reads)
    // Not while somebody waits for an answer: it would queue behind this.
    if (reading || !status.use.server || status.use.state !== "idle" || status.lend.request) return
    offerStale = false
    enqueue(["refresh"], true)
  }

  // Whether an order asks the lender for its offer.
  function reads(order) {
    return order.args[0] === "server" || order.args[0] === "refresh"
  }

  // Whether an order changes what the status says by the time it ends.
  function changes(order) {
    return !reads(order) && order.args[0] !== "forget"
  }

  function next() {
    if (current || queue.length === 0) return
    current = queue[0]
    queue = queue.slice(1)
    _exitCode = -1
    commandProc.command = [script].concat(current.args)
    commandProc.running = true
  }

  function finish() {
    if (!current || commandProc.running) return
    var order = current
    if (_exitCode !== 0) {
      if (order.quiet && status.use.monitors.length > 0) offerStale = true
      // Nobody asked for a quiet reading: it does not replace what an order said.
      else if (!order.quiet || commandError === "" || _readingFailed) {
        commandError = Logic.errorCode(errors.text)
        _readingFailed = reads(order)
      }
    } else if (reads(order)) {
      if (_readingFailed) commandError = ""
    } else if (order.args[0] === "forget" && status.use.server) {
      forgottenName = status.use.server.name
    }
    current = null
    next()
    if (statusProc.running) {
      _again = true
      if (changes(order)) _discard = true
    } else {
      refresh()
    }
  }

  // Shows a choice at once; the next status confirms or corrects it.
  function preview(change) {
    var copy = Util.cloneJson(status)
    change(copy)
    status = copy
    _raw = ""
  }

  function choose(command, monitor, key, value) {
    preview(function(copy) {
      var monitors = copy[command].monitors
      if (value === "default") return
      if (key === "order") { Logic.reorder(monitors, monitor, Number(value)); return }
      monitors.forEach(function(m) {
        if (m.id !== monitor) return
        if (key === "selected" || key === "lent" || key === "allow_changes") m[key] = value === "yes"
        else if (key === "side") m.side = value
        else if (key === "resolution") m.settings.resolution = value.split("x").map(Number)
        else m.settings[key] = Number(value)
      })
    })
    run([command, monitor, key, value])
  }

  function chooseInput(allowed) {
    preview(function(copy) { copy.use.input = allowed })
    run(["input", allowed ? "yes" : "no"])
  }

  function setup(extra) {
    // The launcher hands its arguments to a shell, so the path is quoted.
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation",
                             Util.shellQuote(setupScript)].concat(extra || []))
  }

  Process {
    id: statusProc
    command: [root.script, "status", "--json"]
    onRunningChanged: if (!running && root._again) Qt.callLater(root.refresh)
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: {
        // An order still on its way would be undone on screen by this reading.
        var unsettled = (root.current ? [root.current] : []).concat(root.queue).some(root.changes)
        if (root.sample || root._discard || unsettled) return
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
