import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A row the keyboard and the mouse share: one highlight, at least 44 px tall.
CursorSurface {
  id: root

  property var view
  property string navKey: ""

  signal activated()

  readonly property bool navStop: enabled && navKey !== ""

  hasCursor: navStop && view.cursorKey === navKey
  foreground: view.foreground
  implicitHeight: Math.max(44, Style.space(36))
  onHasCursorChanged: if (hasCursor) view.reveal(root)

  // The theme's hover fill alone is too faint to follow with the keyboard.
  Rectangle {
    anchors.fill: parent
    visible: root.hasCursor
    color: "transparent"
    radius: root.radius
    border.width: 2
    border.color: Commons.Color.accent
  }

  MouseArea {
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onEntered: root.view.cursorKey = root.navKey
    onClicked: root.activated()
  }
}
