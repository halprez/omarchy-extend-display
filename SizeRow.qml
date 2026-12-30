import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Logic.js" as Logic

// A size the monitor does not list, typed as WIDTHxHEIGHT. Enter on the row
// starts typing; Enter applies it and Escape leaves.
NavRow {
  id: root

  property bool invalid: false
  // The monitor stands on its side, which invites typing the size that way.
  property bool turned: false

  signal chosen(string value)

  implicitHeight: Math.max(44, Style.space(36))
                  + (turned || invalid ? notes.implicitHeight + Style.space(6) : 0)
  onActivated: field.forceActiveFocus()

  function apply() {
    var size = Logic.parseResolution(field.text)
    invalid = size === "" && field.text.trim() !== ""
    if (invalid) return
    if (size !== "") chosen(size)
    field.text = ""
    field.focus = false
  }

  Label {
    view: root.view
    anchors.left: parent.left
    anchors.leftMargin: Style.space(10)
    anchors.verticalCenter: field.verticalCenter
    width: parent.width * 0.38
    text: view.t("setting.otherSize")
    dim: true
  }

  TextField {
    id: field
    anchors.right: parent.right
    anchors.rightMargin: Style.space(4)
    y: (Math.max(44, Style.space(36)) - height) / 2
    width: parent.width * 0.56
    height: Math.max(implicitHeight, Style.space(32))
    foreground: root.view.foreground
    font.family: root.view.fontFamily
    placeholderText: root.view.t("size.example")
    maximumLength: 16

    onTextEdited: root.invalid = false
    onActiveFocusChanged: {
      if (activeFocus) {
        root.view.cursorKey = root.navKey
        root.view.editor = field
      } else if (root.view.editor === field) {
        root.view.editor = null
      }
    }
    Keys.onReturnPressed: root.apply()
    Keys.onEnterPressed: root.apply()
    Keys.onEscapePressed: { root.invalid = false; text = ""; focus = false }
    Keys.onTabPressed: focus = false
    Keys.onUpPressed: { focus = false; root.view.move(0, -1) }
    Keys.onDownPressed: { focus = false; root.view.move(0, 1) }
  }

  Column {
    id: notes
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.bottom: parent.bottom
    anchors.leftMargin: Style.space(10)
    anchors.rightMargin: Style.space(10)
    anchors.bottomMargin: Style.space(3)

    Label {
      view: root.view
      width: parent.width
      visible: root.turned
      text: root.view.t("size.unrotated")
      font.pixelSize: Style.font.bodySmall
      dim: true
    }
    Label {
      view: root.view
      width: parent.width
      visible: root.invalid
      text: root.view.t("size.invalid")
      color: Commons.Color.urgent
      font.pixelSize: Style.font.bodySmall
    }
  }
}
