import QtQuick
import qs.Commons
import qs.Ui

NavRow {
  id: root

  property string text: ""
  property bool checked: false

  signal toggled()
  onActivated: toggled()

  opacity: enabled ? 1 : 0.5

  Label {
    view: root.view
    anchors.left: parent.left
    anchors.right: control.left
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: Style.space(10)
    text: root.text
  }

  ToggleSwitch {
    id: control
    anchors.right: parent.right
    anchors.rightMargin: Style.space(4)
    anchors.verticalCenter: parent.verticalCenter
    checked: root.checked
    foreground: root.view.foreground
    interactive: false
  }
}
