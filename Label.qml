import QtQuick
import qs.Commons

// Every text of the panel: plain, because names come from other computers.
Text {
  property var view
  property bool dim: false

  textFormat: Text.PlainText
  color: dim ? view.dimColor : view.foreground
  font.family: view.fontFamily
  font.pixelSize: Style.font.body
  wrapMode: Text.Wrap
}
