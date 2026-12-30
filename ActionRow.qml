import QtQuick
import qs.Commons

// A button. `primary` is the main action of a section.
NavRow {
  id: root

  property string text: ""
  property bool primary: false

  bordered: true
  current: primary && enabled
  opacity: enabled ? 1 : 0.5
  implicitHeight: Math.max(44, Style.space(36), label.implicitHeight + Style.space(16))

  Label {
    id: label
    view: root.view
    anchors.verticalCenter: parent.verticalCenter
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.margins: Style.space(10)
    horizontalAlignment: Text.AlignHCenter
    text: root.text
    maximumLineCount: 2
    elide: Text.ElideRight
    font.bold: root.primary
  }
}
