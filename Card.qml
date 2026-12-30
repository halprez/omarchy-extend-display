import QtQuick
import qs.Commons
import qs.Ui

// A hairline box for what needs attention.
BorderSurface {
  id: root

  property var view
  property color tone: view.foreground
  default property alias content: column.data

  width: parent ? parent.width : 0
  implicitHeight: column.implicitHeight + Style.space(20)
  radius: Style.cornerRadius
  color: Util.alpha(tone, 0.06)
  borderSpec: Border.controlSpec("normal", tone, tone)

  Column {
    id: column
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.margins: Style.space(10)
    spacing: Style.space(8)
  }
}
