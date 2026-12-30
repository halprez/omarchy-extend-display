.pragma library

// Pure rules of the panel: reading `status --json`, the scale drawing and the
// choices offered. Display placement mirrors lib/extend_display/geometry.py.

var SIDES = ["left", "right", "above", "below"]
var ROTATIONS = [0, 90, 180, 270]
var SCALES = [1, 1.25, 1.5, 2]
var PHASES = ["diagnosing", "pairing", "reserving", "showing"]
var MISSING = ["sunshine", "moonlight", "plugin", "ssh", "firewall"]
var ERRORS = ["bad_message", "bad_version", "internal", "no_graphical_session", "not_lent",
              "in_use", "locked", "invalid_value", "no_free_ports", "pair_rejected",
              "pair_timeout", "reply_timeout", "show_timeout", "link_lost", "video_lost",
              "reclaimed", "monitor_gone", "no_moonlight", "unreachable", "no_server", "no_monitors",
              "request_expired"]
// Failures that Prepare may fix.
var PREPARABLE = ["unreachable", "bad_version", "no_moonlight"]
var FIELDS = ["resolution", "rotation", "scale", "fps"]

// Names come from other computers; some Omarchy components pick their own text format.
function plain(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/</g, "\u2039").replace(/>/g, "\u203a").replace(/&/g, "+")
}

function text(value) {
  return typeof value === "string" ? value.slice(0, 128) : ""
}

function list(value, limit) {
  return Array.isArray(value) ? value.slice(0, limit || 16) : []
}

function errorCode(raw) {
  var code = String(raw || "").trim().split("\n").pop()
  return ERRORS.indexOf(code) >= 0 ? code : "internal"
}

function errorText(strings, error, monitors) {
  var screen = (monitors || []).filter(function(m) { return m.id === error.monitor })[0]
  var key = error.code === "reclaimed" && !screen ? "reclaimedUnlisted" : error.code
  var field = strings.t("field." + (error.field || "any"))
  var holder = error.holder || strings.t("error.someone")
  return strings.t("error." + key)
    .replace("{monitor}", function() { return screen.name })
    .replace("{field}", function() { return field })
    .replace("{holder}", function() { return holder })
}

// The bar tooltip does not wrap on its own.
function wrap(value, width) {
  return value.split(" ").reduce(function(lines, word) {
    var last = lines[lines.length - 1]
    if (last !== "" && last.length + word.length >= width) lines.push(word)
    else lines[lines.length - 1] = last === "" ? word : last + " " + word
    return lines
  }, [""]).join("\n")
}

// "1600x900" for a size typed within the limits of the contract, else "".
function parseResolution(value) {
  var match = /^\s*(\d+)\s*[x\u00d7*]\s*(\d+)\s*$/i.exec(value)
  if (!match) return ""
  var width = Number(match[1]), height = Number(match[2])
  var fits = width >= 640 && width <= 3840 && height >= 480 && height <= 2160
  return fits ? width + "x" + height : ""
}

// Chosen screens first, nearest to your own first; a screen's number is its
// place here, in the list and in the drawing.
function ranked(monitors) {
  return monitors.map(function(m, i) { return { m: m, i: i } })
    .sort(function(a, b) { return (b.m.selected - a.m.selected) || (a.m.order - b.m.order) || (a.i - b.i) })
    .map(function(entry) { return entry.m })
}

function reorder(monitors, id, position) {
  var all = ranked(monitors)
  var from = all.map(function(m) { return m.id }).indexOf(id)
  if (from < 0) return
  all.splice(position, 0, all.splice(from, 1)[0])
  all.forEach(function(m, i) { m.order = i })
}

function monitor(raw) {
  var settings = raw.settings || {}
  var resolution = list(settings.resolution, 2)
  return {
    id: text(raw.id),
    name: text(raw.name),
    settings: {
      resolution: [Number(resolution[0]) || 1920, Number(resolution[1]) || 1080],
      rotation: Number(settings.rotation) || 0,
      scale: Number(settings.scale) || 1,
      fps: Number(settings.fps) || 60
    },
    allow_changes: raw.allow_changes === true,
    modes: list(raw.modes, 128),
    fps_options: list(raw.fps_options),
    selected: raw.selected === true,
    side: SIDES.indexOf(raw.side) >= 0 ? raw.side : "right",
    order: Number(raw.order) || 0,
    holder: text(raw.holder),
    lent: raw.lent === true,
    used_by: text(raw.used_by)
  }
}

function emptyStatus() {
  return normalize({})
}

function normalize(raw) {
  var use = (raw && raw.use) || {}
  var lend = (raw && raw.lend) || {}
  var setup = (raw && raw.setup) || {}
  var server = use.server
  var request = lend.request
  var error = use.error
  return {
    use: {
      state: ["connecting", "active"].indexOf(use.state) >= 0 ? use.state : "idle",
      phase: text(use.phase) || "idle",
      server: server ? { host: text(server.host), name: text(server.name) || text(server.host) } : null,
      // A destination starting with "-" would be read as an option.
      hosts: list(use.hosts, 32).map(text).filter(function(h) { return h !== "" && h.charAt(0) !== "-" }),
      error: error ? {
        code: errorCode(error.code),
        field: FIELDS.indexOf(error.field) >= 0 ? error.field : "",
        monitor: text(error.monitor),
        holder: text(error.holder)
      } : null,
      input: use.input !== false,
      slow_link: use.slow_link === true,
      own: list(use.own).map(function(o) {
        return { id: text(o.id), name: text(o.name), x: Number(o.x) || 0, y: Number(o.y) || 0,
                 width: Number(o.width) || 1, height: Number(o.height) || 1 }
      }),
      monitors: list(use.monitors).map(monitor)
    },
    lend: {
      monitors: list(lend.monitors).map(monitor),
      request: request ? { id: text(request.id), name: text(request.name) } : null,
      known: list(lend.known, 64).map(function(k) { return { id: text(k.id), name: text(k.name) } })
    },
    setup: {
      missing: list(setup.missing).filter(function(m) { return MISSING.indexOf(m) >= 0 })
    }
  }
}

// How often to read the status. A pairing request can only reach a computer
// that lends something, and it waits 60 s for an answer.
function pollInterval(status, panelOpen) {
  if (panelOpen) return 2000
  if (status.use.state !== "idle") return 3000
  var lending = status.lend.monitors.some(function(m) { return m.lent })
  return lending ? 5000 : 20000
}

function resolutions(m) {
  var seen = {}, out = []
  var all = m.modes.concat([m.settings.resolution])
  for (var i = 0; i < all.length; i++) {
    var key = Number(all[i][0]) + "x" + Number(all[i][1])
    if (!seen[key]) {
      seen[key] = true
      out.push({ value: key, width: Number(all[i][0]), height: Number(all[i][1]) })
    }
  }
  return out.sort(function(a, b) { return b.width * b.height - a.width * a.height })
}

function logicalSize(settings) {
  var turned = settings.rotation === 90 || settings.rotation === 270
  var width = settings.resolution[turned ? 1 : 0]
  var height = settings.resolution[turned ? 0 : 1]
  return { width: Math.round(width / settings.scale), height: Math.round(height / settings.scale) }
}

function beside(placed, size, side) {
  var reach = {
    left: function(r) { return r.x },
    right: function(r) { return -(r.x + r.width) },
    above: function(r) { return r.y },
    below: function(r) { return -(r.y + r.height) }
  }[side]
  var across = side === "left" || side === "right" ? "y" : "x"
  var near = placed.reduce(function(best, r) {
    return reach(r) < reach(best) || (reach(r) === reach(best) && r[across] < best[across]) ? r : best
  })
  return {
    x: side === "left" ? near.x - size.width : side === "right" ? near.x + near.width : near.x,
    y: side === "above" ? near.y - size.height : side === "below" ? near.y + near.height : near.y,
    width: size.width,
    height: size.height
  }
}

// Rectangles of every display scaled into a box. Chosen screens are placed
// first, so the ones left out never push them away.
function drawing(own, monitors, boxWidth, boxHeight) {
  var placed = own.map(function(o) {
    return { x: o.x, y: o.y, width: o.width, height: o.height, own: true, name: o.name, id: o.id }
  })
  if (placed.length === 0) placed.push({ x: 0, y: 0, width: 1920, height: 1080, own: true, name: "", id: "" })
  ranked(monitors).forEach(function(m, i) {
    var rect = beside(placed, logicalSize(m.settings), m.side)
    rect.own = false
    rect.id = m.id
    rect.name = m.name
    rect.number = i + 1
    rect.selected = m.selected
    rect.rotation = m.settings.rotation
    placed.push(rect)
  })
  var left = Math.min.apply(null, placed.map(function(r) { return r.x }))
  var top = Math.min.apply(null, placed.map(function(r) { return r.y }))
  var width = Math.max.apply(null, placed.map(function(r) { return r.x + r.width })) - left
  var height = Math.max.apply(null, placed.map(function(r) { return r.y + r.height })) - top
  var factor = Math.min(boxWidth / width, boxHeight / height)
  var dx = (boxWidth - width * factor) / 2
  return placed.map(function(r) {
    r.x = Math.round((r.x - left) * factor + dx)
    r.y = Math.round((r.y - top) * factor)
    r.width = Math.round(r.width * factor)
    r.height = Math.round(r.height * factor)
    return r
  })
}
