# Extend Display contract, version 1

Two contracts: the messages between both computers, and `extend-display status --json`,
which the panel renders. *Lender* shares monitors (spec: servidor); *borrower* uses them
(spec: cliente).

## Control channel

One JSON object per line over SSH, UTF-8, at most 65536 bytes including the newline.
Every message has `v` (1), `type` and `session` (32 hex characters, chosen by the borrower).

Schemas are closed: unknown or missing fields, duplicate keys, wrong types and unknown types
are rejected. Human text (`name`, `holder`) has 1 to 128 characters with no control or
formatting characters; it is data, to be shown as plain text only. A monitor is named on the
wire by `monitor`, an opaque id of 16 hex characters.

| Type | From | Fields | Meaning |
|---|---|---|---|
| `hello` | borrower | `name`, `forgotten` (optional) | Opens the session. `forgotten` is `true` after `forget` until a pairing succeeds: the lender drops its acceptance of this computer, so a person is asked again |
| `offer` | lender | `name`, `monitors[]`, `link_speed` (optional) | Shared monitors only; may be empty. `link_speed` is the lender's wired card in Mb/s |
| `preferences` | borrower | `monitors[]` of `monitor`, `choices` | Check choices before asking anyone to pair |
| `accepted` | lender | `monitors[]` of `monitor`, `settings` | The choices are allowed; nothing is reserved yet |
| `pair` | borrower | `monitor`, `port`, `pin` | Pair with the Sunshine instance on base `port` |
| `paired` | lender | `monitor` | Also the answer when already paired |
| `reserve` | borrower | `monitors[]` of `monitor`, `choices` | All or none; permissions are checked again |
| `reserved` | lender | `monitors[]` of `monitor`, `settings` | Effective settings |
| `show` | borrower | `monitors[]` of `monitor`, `port` | Open Moonlight full screen |
| `shown` | lender | `monitor` | Window placed and video arriving |
| `heartbeat` | both | `video[]` of monitor ids | Every 2 s; lists monitors with video (empty from the borrower) |
| `reclaim` | lender | `monitor` | The lender takes the monitor back |
| `close` | both | `code` (optional) | End of session |
| `error` | both | `code`, `monitor` and `holder` (optional) | A request was refused or failed |

`settings` has all of `resolution` (`[width, height]`, always unrotated), `rotation` (0, 90,
180, 270), `scale` (1, 1.25, 1.5, 2) and `fps`. `choices` has any subset of them.
Each offered monitor has `monitor`, `name`, `settings` (the lender's effective values),
`allow_changes`, `modes` (`[width, height, refresh]`) and optionally `holder`.

## Examples

Offer. The second monitor does not allow changes.

```jsonl
{"v":1,"type":"hello","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","name":"laptop"}
{"v":1,"type":"offer","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","name":"desk","monitors":[{"monitor":"9441744100f356c0","name":"Example Vendor 24 wide","settings":{"resolution":[1920,1080],"rotation":0,"scale":1,"fps":60},"allow_changes":true,"modes":[[1920,1080,60.0],[1920,1080,74.97],[1600,900,60.0]]},{"monitor":"2e7f1b6813054fdb","name":"Example Vendor 27 tall","settings":{"resolution":[1920,1080],"rotation":270,"scale":1,"fps":60},"allow_changes":false,"modes":[[1920,1080,60.0],[1920,1080,74.97]]}]}
```

Settings check and pairing. The PIN is single-use and never logged.

```jsonl
{"v":1,"type":"preferences","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitors":[{"monitor":"9441744100f356c0","choices":{"resolution":[1600,900]}},{"monitor":"2e7f1b6813054fdb","choices":{}}]}
{"v":1,"type":"accepted","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitors":[{"monitor":"9441744100f356c0","settings":{"resolution":[1600,900],"rotation":0,"scale":1,"fps":60}},{"monitor":"2e7f1b6813054fdb","settings":{"resolution":[1920,1080],"rotation":270,"scale":1,"fps":60}}]}
```

```jsonl
{"v":1,"type":"pair","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitor":"9441744100f356c0","port":48089,"pin":"4821"}
{"v":1,"type":"paired","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitor":"9441744100f356c0"}
```

Reservation and display.

```jsonl
{"v":1,"type":"reserve","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitors":[{"monitor":"9441744100f356c0","choices":{"resolution":[1600,900]}},{"monitor":"2e7f1b6813054fdb","choices":{}}]}
{"v":1,"type":"reserved","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitors":[{"monitor":"9441744100f356c0","settings":{"resolution":[1600,900],"rotation":0,"scale":1,"fps":60}},{"monitor":"2e7f1b6813054fdb","settings":{"resolution":[1920,1080],"rotation":270,"scale":1,"fps":60}}]}
```

```jsonl
{"v":1,"type":"show","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitors":[{"monitor":"9441744100f356c0","port":48089},{"monitor":"2e7f1b6813054fdb","port":48189}]}
{"v":1,"type":"shown","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitor":"9441744100f356c0"}
```

While connected, and ending.

```jsonl
{"v":1,"type":"heartbeat","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","video":["9441744100f356c0","2e7f1b6813054fdb"]}
{"v":1,"type":"reclaim","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","monitor":"9441744100f356c0"}
{"v":1,"type":"close","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35"}
{"v":1,"type":"close","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","code":"video_lost"}
{"v":1,"type":"error","session":"3f9c2a7d5b1e4c8f9a0d6e2b7c4f1a35","code":"in_use","monitor":"9441744100f356c0","holder":"other-laptop"}
```

## Error codes

Codes are stable; the panel translates them.

| Code | Meaning |
|---|---|
| `bad_message` | Not a valid message: size, encoding, unknown or wrong field |
| `bad_version` | The other side speaks another protocol version |
| `internal` | Unexpected failure; details stay in the local log |
| `no_graphical_session` | Zero or several Hyprland instances |
| `not_lent` | The monitor is not shared |
| `in_use` | Reserved by another computer (`holder`) |
| `locked` | A setting the lender does not allow to change |
| `invalid_value` | A setting out of range |
| `no_free_ports` | No free port block |
| `pair_rejected` | Pairing refused on the lender |
| `pair_timeout` | Nobody accepted within 60 s |
| `reply_timeout` | No answer within 10 s |
| `show_timeout` | Displays not shown within 15 s |
| `link_lost` | 10 s without heartbeat |
| `video_lost` | 10 s without video |
| `reclaimed` | The lender took its monitor back |
| `monitor_gone` | A monitor in use was unplugged from the lender |
| `no_moonlight` | Moonlight is not installed on the lender; answered before asking anyone there |
| `unreachable` | Local: SSH ended before the first offer (computer off, no access, plugin not installed there) |
| `no_server` | Local: no lender chosen yet |
| `no_monitors` | Local: no monitor chosen yet |
| `request_expired` | Local: that pairing request is no longer waiting |

## `status --json`

One object with three sections, always present.

`use` (this computer borrowing):

| Field | Values |
|---|---|
| `state` | `idle`, `connecting`, `active`: the bar icon (cleaning up counts as `connecting`) |
| `phase` | `idle`, `diagnosing`, `pairing`, `reserving`, `showing`, `active`, `cleaning` |
| `server` | `{host, name}` or `null` |
| `error` | `null`, or `{code, field, monitor, holder}` of the last failure |
| `input` | `true` (default) when the lender's keyboard and mouse control this computer |
| `slow_link` | `true` when the wired card of either computer runs at 100 Mb/s or less |
| `own[]` | `id`, `name`, `x`, `y`, `width`, `height` in logical pixels |
| `monitors[]` | Offered monitors: `id`, `name`, `settings`, `allow_changes`, `modes`, `fps_options`, `selected`, `side` (`left`, `right`, `above`, `below`), `order` (0 is nearest to your own screen), `holder` |

`lend.monitors[]` (this computer lending): `id`, `name`, `lent`, `allow_changes`, `settings`
(effective defaults), `modes`, `fps_options`, `used_by` (name or `null`).

`setup.missing[]`: any of `sunshine`, `moonlight`, `plugin`, `ssh`, `firewall`. `sunshine` only once a
lender is chosen: a computer that only lends does not need it.

`bin/extend-display-setup` runs Prepare in a terminal; `choose` always asks which computer to use, even
if one is chosen; `remove` runs Remove.

`use.error` stays until the next connection. It also goes when another computer is chosen (with
`server` or in Prepare) and on `forget`; reading an offer with `server` or `refresh` drops
`unreachable` and `bad_version`, and Prepare drops `no_moonlight` once Moonlight is there.

The logical size of a virtual display, for the scale drawing, is `resolution` with width and
height swapped at 90 or 270 degrees, divided by `scale`.

Also present:

| Field | Values |
|---|---|
| `use.hosts[]` | SSH destinations offered as servers, as plain strings |
| `lend.request` | `null`, or `{id, name}`: a computer asking to pair, waiting for an answer here |
| `lend.known[]` | `{id, name}` of every computer accepted here before; it is not asked about again |

## Commands

The panel runs these as argument lists. They print nothing on success; on failure they exit
with 1 and print one error code to standard error. The panel then reads `status --json`.

| Command | Effect |
|---|---|
| `status --json` | The object above; never waits for the other computer |
| `server HOST` | Choose the lender and read its offer |
| `refresh` | Read the offer of the chosen lender again |
| `use MONITOR KEY VALUE` | Fails with `locked` for a setting the lender fixed. Keys: `selected` (`yes`, `no`), `side`, `order`, `resolution` (`1920x1080`), `rotation`, `scale`, `fps`; the value `default` drops a choice |
| `input yes`, `input no` | Let the lender's keyboard and mouse control this computer, or only show the picture. Applies from the next connection |
| `connect`, `disconnect`, `toggle` | Start or end the connection; they return at once, progress is in `status` |
| `lend MONITOR KEY VALUE` | `lent`, `allow_changes` (`yes`, `no`), or a default: `resolution`, `rotation`, `scale`, `fps` |
| `answer ID yes`, `answer ID no` | Reply to `lend.request` |
| `reclaim MONITOR` | Take a lent monitor back |
| `forget` | Unpair from the chosen lender, disconnecting first; the next connection asks there again (`hello.forgotten`), even if unpairing failed |
| `revoke ID` | Lender: forget a computer of `lend.known`, taking back what it uses; its next connection asks here again |
| `serve` | Lender's end of the control channel; only SSH runs it |

### Borrower with two displays connected

```json
{
  "v": 1,
  "use": {
    "state": "active",
    "phase": "active",
    "server": {
      "host": "desk",
      "name": "desk"
    },
    "error": null,
    "slow_link": false,
    "own": [
      {
        "id": "own-1",
        "name": "Built-in",
        "x": 0,
        "y": 0,
        "width": 1920,
        "height": 1200
      }
    ],
    "monitors": [
      {
        "id": "9441744100f356c0",
        "name": "Example Vendor 24 wide",
        "settings": {
          "resolution": [
            1920,
            1080
          ],
          "rotation": 0,
          "scale": 1,
          "fps": 60
        },
        "allow_changes": true,
        "modes": [
          [
            1920,
            1080,
            60.0
          ],
          [
            1920,
            1080,
            74.97
          ],
          [
            1600,
            900,
            60.0
          ]
        ],
        "fps_options": [
          30,
          60,
          75
        ],
        "selected": true,
        "side": "right",
        "order": 0,
        "holder": null
      },
      {
        "id": "2e7f1b6813054fdb",
        "name": "Example Vendor 27 tall",
        "settings": {
          "resolution": [
            1920,
            1080
          ],
          "rotation": 270,
          "scale": 1,
          "fps": 60
        },
        "allow_changes": false,
        "modes": [
          [
            1920,
            1080,
            60.0
          ],
          [
            1920,
            1080,
            74.97
          ]
        ],
        "fps_options": [
          30,
          60,
          75
        ],
        "selected": true,
        "side": "right",
        "order": 1,
        "holder": null
      }
    ]
  },
  "lend": {
    "monitors": []
  },
  "setup": {
    "missing": []
  }
}
```

### Lender with one monitor in use

```json
{
  "v": 1,
  "use": {
    "state": "idle",
    "phase": "idle",
    "server": null,
    "error": null,
    "slow_link": false,
    "own": [],
    "monitors": []
  },
  "lend": {
    "monitors": [
      {
        "id": "9441744100f356c0",
        "name": "Example Vendor 24 wide",
        "lent": true,
        "allow_changes": true,
        "settings": {
          "resolution": [
            1920,
            1080
          ],
          "rotation": 0,
          "scale": 1,
          "fps": 60
        },
        "modes": [
          [
            1920,
            1080,
            60.0
          ],
          [
            1920,
            1080,
            74.97
          ],
          [
            1600,
            900,
            60.0
          ]
        ],
        "fps_options": [
          30,
          60,
          75
        ],
        "used_by": "laptop"
      },
      {
        "id": "2e7f1b6813054fdb",
        "name": "Example Vendor 27 tall",
        "lent": false,
        "allow_changes": true,
        "settings": {
          "resolution": [
            1920,
            1080
          ],
          "rotation": 270,
          "scale": 1,
          "fps": 60
        },
        "modes": [
          [
            1920,
            1080,
            60.0
          ],
          [
            1920,
            1080,
            74.97
          ]
        ],
        "fps_options": [
          30,
          60,
          75
        ],
        "used_by": null
      }
    ]
  },
  "setup": {
    "missing": []
  }
}
```

### Borrower after a failure, with setup pending

```json
{
  "v": 1,
  "use": {
    "state": "idle",
    "phase": "idle",
    "server": {
      "host": "desk",
      "name": "desk"
    },
    "error": {
      "code": "show_timeout",
      "field": null,
      "monitor": null,
      "holder": null
    },
    "slow_link": true,
    "own": [
      {
        "id": "own-1",
        "name": "Built-in",
        "x": 0,
        "y": 0,
        "width": 1920,
        "height": 1200
      }
    ],
    "monitors": []
  },
  "lend": {
    "monitors": []
  },
  "setup": {
    "missing": [
      "sunshine",
      "firewall"
    ]
  }
}
```
