import QtQuick
import qs.Commons
import qs.Commons as Commons

// One value out of a few: Left and Right (or the arrows) change it.
NavRow {
  id: root

  property string label: ""
  property var options: []  // [{ value, label }]
  property string value: ""
  property bool locked: false

  signal chosen(string value)
  signal restored()

  readonly property int index: {
    for (var i = 0; i < options.length; i++) if (options[i].value === value) return i
    return -1
  }

  function step(direction) {
    if (options.length < 2) return
    var n = options.length
    chosen(options[((index < 0 ? 0 : index + direction) + n) % n].value)
  }

  enabled: !locked
  onActivated: step(1)

  Label {
    id: name
    view: root.view
    anchors.left: parent.left
    anchors.leftMargin: Style.space(10)
    anchors.verticalCenter: parent.verticalCenter
    width: parent.width * 0.38
    text: root.label
    dim: true
  }

  Row {
    anchors.right: parent.right
    anchors.rightMargin: Style.space(4)
    anchors.verticalCenter: parent.verticalCenter

    Arrow { glyph: Commons.I18n.rightToLeft ? "\u203a" : "\u2039"; direction: -1 }

    Label {
      view: root.view
      anchors.verticalCenter: parent.verticalCenter
      width: root.width - name.width - 88 - Style.space(20)
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.NoWrap
      elide: Text.ElideRight
      text: (root.locked ? String.fromCodePoint(0xF033E) + "  " : "")
            + (root.index >= 0 ? root.options[root.index].label : "")
      dim: root.locked
    }

    Arrow { glyph: Commons.I18n.rightToLeft ? "\u2039" : "\u203a"; direction: 1 }
  }

  component Arrow: Item {
    property string glyph: ""
    property int direction: 1
    width: 44
    height: root.height
    opacity: !root.locked && root.options.length > 1 ? 1 : 0

    Label {
      view: root.view
      anchors.centerIn: parent
      text: parent.glyph
      font.pixelSize: Style.font.heading
    }

    MouseArea {
      anchors.fill: parent
      enabled: parent.opacity > 0
      cursorShape: Qt.PointingHandCursor
      onClicked: { root.view.cursorKey = root.navKey; root.step(parent.direction) }
    }
  }
}
