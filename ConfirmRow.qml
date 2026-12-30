import QtQuick

// A button that takes a second press; leaving the row withdraws the first.
ActionRow {
  id: root

  property string target: ""  // what the press is about
  property string idleText: ""
  property string confirmText: ""
  property string armedFor: ""
  property double armedAt: 0
  readonly property bool armed: armedFor !== "" && armedFor === target

  signal confirmed()

  primary: armed
  text: armed ? confirmText : idleText
  onHasCursorChanged: if (!hasCursor) armedFor = ""
  onActivated: {
    if (!armed) {
      armedFor = target
      armedAt = Date.now()
    } else if (Date.now() - armedAt > Application.styleHints.mouseDoubleClickInterval) {
      // Sooner than that it is a double click, not a confirmation.
      armedFor = ""
      confirmed()
    }
  }
}
