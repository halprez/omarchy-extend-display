import QtQuick
import qs.Commons

// Header of one monitor; its settings unfold under it.
NavRow {
  id: root

  property string title: ""
  property string summary: ""
  property bool open: false
  property bool alert: false

  bordered: true
  implicitHeight: Math.max(44, labels.implicitHeight + Style.space(12))

  Column {
    id: labels
    anchors.left: parent.left
    anchors.right: chevron.left
    anchors.verticalCenter: parent.verticalCenter
    anchors.leftMargin: Style.space(10)
    anchors.rightMargin: Style.space(8)

    Label {
      view: root.view
      width: parent.width
      wrapMode: Text.NoWrap
      elide: Text.ElideRight
      text: root.title
      font.bold: true
    }
    Label {
      view: root.view
      width: parent.width
      text: root.summary
      maximumLineCount: 2
      elide: Text.ElideRight
      color: root.alert ? root.view.urgent : root.view.dimColor
      font.pixelSize: Style.font.bodySmall
    }
  }

  Label {
    id: chevron
    view: root.view
    anchors.right: parent.right
    anchors.rightMargin: Style.space(10)
    anchors.verticalCenter: parent.verticalCenter
    text: String.fromCodePoint(root.open ? 0xF0143 : 0xF0140)
    dim: true
  }
}
