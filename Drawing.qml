import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Logic.js" as Logic

// Your screens and the offered ones, to scale and where they will be.
Item {
  id: root

  property var view
  property var own: []
  property var monitors: []
  property string current: ""

  signal picked(string id)

  implicitHeight: tiles.reduce(function(max, t) { return Math.max(max, t.y + t.height) }, 0)
  readonly property var tiles: Logic.drawing(own, monitors, width, Style.space(150))

  Repeater {
    model: root.tiles

    Rectangle {
      id: tile
      required property var modelData
      readonly property bool borrowed: !modelData.own
      readonly property bool chosen: borrowed && modelData.selected

      x: modelData.x + 1
      y: modelData.y + 1
      width: Math.max(1, modelData.width - 2)
      height: Math.max(1, modelData.height - 2)
      radius: 0
      color: chosen ? Style.selectedFillFor(root.view.foreground, Commons.Color.accent)
                    : (borrowed ? "transparent" : Style.normalFillFor(root.view.foreground, Commons.Color.accent))
      border.width: borrowed && root.current === modelData.id ? 2 : 1
      border.color: chosen ? Commons.Color.accent : Util.alpha(root.view.foreground, borrowed ? 0.3 : 0.6)

      Column {
        anchors.centerIn: parent
        width: parent.width - Style.space(6)

        Label {
          view: root.view
          width: parent.width
          horizontalAlignment: Text.AlignHCenter
          wrapMode: Text.NoWrap
          elide: Text.ElideRight
          text: tile.borrowed ? String(tile.modelData.number) : root.view.t("use.yours")
          font.bold: true
          dim: tile.borrowed && !tile.chosen
        }
        Label {
          view: root.view
          width: parent.width
          visible: tile.borrowed && tile.modelData.rotation !== 0 && tile.height > Style.space(36)
          horizontalAlignment: Text.AlignHCenter
          text: "\u21bb " + tile.modelData.rotation + "\u00b0"
          font.pixelSize: Style.font.caption
          dim: true
        }
      }

      MouseArea {
        anchors.fill: parent
        enabled: tile.borrowed
        cursorShape: Qt.PointingHandCursor
        onClicked: root.picked(tile.modelData.id)
      }
    }
  }
}
