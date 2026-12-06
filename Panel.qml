pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root
  moduleName: "frostmute.omamazon-tv"
  ipcTarget: "frostmute.omamazon-tv"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root
  property var client: null

  property string activeTab: "remote" // "remote" | "apps" | "devices"
  property string appFilter: ""
  property string pinInput: ""

  readonly property color fg: Commons.Color.popups.text || Commons.Color.foreground
  readonly property color mutedFg: Qt.darker(fg, 1.45)
  readonly property color accentColor: Commons.Color.accent
  readonly property color urgentColor: Commons.Color.urgent
  readonly property color cardTint: Qt.rgba(fg.r, fg.g, fg.b, 0.06)
  readonly property color borderTint: Qt.rgba(fg.r, fg.g, fg.b, 0.16)

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  onOpenedChanged: {
    if (opened && root.client) {
      root.client.refreshStatus()
      if (root.client.hasDevice && root.client.isPaired && root.client.apps.length === 0) {
        root.client.fetchApps()
      }
    }
  }

  readonly property var filteredApps: {
    var list = (root.client && root.client.apps) ? root.client.apps : []
    var q = root.appFilter.trim().toLowerCase()
    if (!q) return list
    var out = []
    for (var i = 0; i < list.length; i++) {
      var item = list[i]
      if (!item) continue
      var n = String(item.name || "").toLowerCase()
      var p = String(item.package || "").toLowerCase()
      if (n.indexOf(q) !== -1 || p.indexOf(q) !== -1) out.push(item)
    }
    return out
  }

  function triggerProButton(slotObj) {
    if (!root.client || !slotObj) return
    if (slotObj.kind === "app") {
      root.client.launchApp(slotObj.value, slotObj.label)
    } else {
      root.client.sendKey(slotObj.value, slotObj.label)
    }
  }

  function _proSlot(idx) {
    if (!root.client || !root.client.proButtons || idx >= root.client.proButtons.length) return null
    return root.client.proButtons[idx]
  }

  function _presetSlot(idx) {
    if (!root.client || !root.client.presets || idx >= root.client.presets.length) return null
    return root.client.presets[idx]
  }

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.fg
    font.family: Style.font.family
    font.pixelSize: Style.font.body
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    contentWidth: Style.space(356)
    contentHeight: Style.space(580)

    content: Component {
      Item {
        id: cardRoot
        anchors.fill: parent

        readonly property bool editorFocused:
          tvTextField.activeFocus ||
          pinField.activeFocus ||
          appSearchField.activeFocus ||
          hostField.activeFocus ||
          aliasField.activeFocus

        Component.onCompleted: {
          panel.focusTarget = keyCatcher
        }

        PanelKeyCatcher {
          id: keyCatcher
          anchors.fill: parent
          blocked: cardRoot.editorFocused

          onCloseRequested: root.close()

          onTabRequested: function(dir) {
            var order = ["remote", "apps", "devices"]
            var idx = order.indexOf(root.activeTab)
            var next = (idx + dir + order.length) % order.length
            root.activeTab = order[next]
            if (root.activeTab === "apps" && root.client && root.client.apps.length === 0) {
              root.client.fetchApps()
            }
          }

          onMoveRequested: function(dx, dy) {
            if (root.activeTab !== "remote" || !root.client) return
            if (dy < 0) root.client.sendKey("dpad_up", "Up")
            else if (dy > 0) root.client.sendKey("dpad_down", "Down")
            else if (dx < 0) root.client.sendKey("dpad_left", "Left")
            else if (dx > 0) root.client.sendKey("dpad_right", "Right")
          }

          onActivateRequested: function() {
            if (root.activeTab !== "remote" || !root.client) return
            root.client.sendKey("select", "OK")
          }

          onReturnRequested: function() {
            if (root.activeTab !== "remote" || !root.client) return
            root.client.sendKey("back", "Back")
          }

          onTextKey: function(t) {
            if (root.activeTab !== "remote" || !root.client) return
            if (t === "h" || t === "H") root.client.sendKey("home", "Home")
            else if (t === "m" || t === "M") root.client.sendKey("menu", "Menu")
            else if (t === " ") root.client.sendKey("play_pause", "Play/Pause")
            else if (t === "g" || t === "G") root.client.sendKey("guide", "Guide")
            else if (t === "+" || t === "=") root.client.sendKey("volume_up", "Vol +")
            else if (t === "-") root.client.sendKey("volume_down", "Vol -")
            else if (t === "0") root.client.sendKey("mute", "Mute")
            else if (t === "p" || t === "P") root.client.sendKey("sleep", "Sleep")
            else if (t === "r" || t === "R") root.client.ringRemotes()
            else if (t === "[") root.client.sendKey("rewind", "Rewind")
            else if (t === "]") root.client.sendKey("fast_forward", "Fast Forward")
            else if (t === "/") tvTextField.forceActiveFocus()
          }

          ColumnLayout {
            anchors.fill: parent
            anchors.margins: Style.spacing.sm
            spacing: Style.spacing.sm

            // --- Header ---
            RowLayout {
              Layout.fillWidth: true
              spacing: Style.spacing.xs

              PlainText {
                text: "󰻅"
                font.pixelSize: Style.font.title * 1.15
                color: root.accentColor
              }

              ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                PlainText {
                  Layout.fillWidth: true
                  text: (root.client && root.client.hasDevice)
                    ? (root.client.activeDevice.name || root.client.activeDevice.host)
                    : strings.t("plugin.title")
                  font.bold: true
                  elide: Text.ElideRight
                }

                PlainText {
                  Layout.fillWidth: true
                  text: (root.client && root.client.hasDevice)
                    ? ((root.client.activeDevice.modelLabel || "Fire TV") + " · " + root.client.activeDevice.host)
                    : strings.t("bar.noDevice")
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                  elide: Text.ElideRight
                }
              }

              // Status / Pair button
              Button {
                visible: root.client && root.client.hasDevice && !root.client.isPaired
                text: strings.t("action.pair")
                iconText: "󰌆"
                bordered: true
                accent: root.accentColor
                onClicked: if (root.client) root.client.startPairing()
              }

              Button {
                visible: !root.client || !root.client.hasDevice
                text: strings.t("action.scan")
                iconText: "󰑐"
                bordered: true
                onClicked: if (root.client) root.client.discoverDevices()
              }

              Rectangle {
                visible: root.client && root.client.hasDevice && root.client.isPaired
                radius: height / 2
                color: Qt.rgba(root.accentColor.r, root.accentColor.g, root.accentColor.b, 0.18)
                border.width: 1
                border.color: Qt.rgba(root.accentColor.r, root.accentColor.g, root.accentColor.b, 0.45)
                implicitWidth: pairedLbl.implicitWidth + Style.space(12)
                implicitHeight: pairedLbl.implicitHeight + Style.space(4)

                PlainText {
                  id: pairedLbl
                  anchors.centerIn: parent
                  text: root.client && root.client.restTrusted ? strings.t("label.pairedBadge") : "Trust required"
                  font.pixelSize: Style.font.caption
                  color: root.accentColor
                }
              }
            }

            // --- Tab Bar ---
            RowLayout {
              Layout.fillWidth: true
              spacing: Style.spacing.xs

              Button {
                Layout.fillWidth: true
                text: strings.t("tab.remote")
                iconText: "󰑔"
                selected: root.activeTab === "remote"
                bordered: true
                onClicked: root.activeTab = "remote"
              }
              Button {
                Layout.fillWidth: true
                text: strings.t("tab.apps")
                iconText: "󰀻"
                selected: root.activeTab === "apps"
                bordered: true
                onClicked: {
                  root.activeTab = "apps"
                  if (root.client && root.client.apps.length === 0) root.client.fetchApps()
                }
              }
              Button {
                Layout.fillWidth: true
                text: strings.t("tab.devices")
                iconText: "󰔂"
                selected: root.activeTab === "devices"
                bordered: true
                onClicked: root.activeTab = "devices"
              }
            }

            // --- Inline PIN Pairing Banner ---
            Rectangle {
              Layout.fillWidth: true
              visible: root.client && root.client.pairingPromptOpen
              color: root.cardTint
              border.width: 1
              border.color: root.accentColor
              radius: Style.cornerRadius
              implicitHeight: pinCol.implicitHeight + Style.space(16)

              ColumnLayout {
                id: pinCol
                anchors.fill: parent
                anchors.margins: Style.space(8)
                spacing: Style.space(6)

                PlainText {
                  Layout.fillWidth: true
                  text: strings.t("status.pinSent")
                  font.pixelSize: Style.font.caption
                  wrapMode: Text.WordWrap
                }

                RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(6)

                  TextField {
                    id: pinField
                    Layout.fillWidth: true
                    placeholderText: strings.t("label.pinPlaceholder")
                    maximumLength: 8
                    onAccepted: {
                      if (root.client && text.trim()) {
                        root.client.verifyPin(text)
                        text = ""
                      }
                    }
                  }

                  Button {
                    text: strings.t("action.verify")
                    bordered: true
                    selected: true
                    onClicked: {
                      if (root.client && pinField.text.trim()) {
                        root.client.verifyPin(pinField.text)
                        pinField.text = ""
                      }
                    }
                  }

                  Button {
                    text: strings.t("action.cancel")
                    bordered: true
                    onClicked: {
                      if (root.client) root.client.pairingPromptOpen = false
                      pinField.text = ""
                    }
                  }
                }
              }
            }

            // ======================== TAB 1: REMOTE ========================
            ColumnLayout {
              Layout.fillWidth: true
              Layout.fillHeight: true
              visible: root.activeTab === "remote"
              spacing: Style.spacing.xs

              // Quick Text Input (Fire TV Mobile Keyboard parity)
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(4)

                TextField {
                  id: tvTextField
                  Layout.fillWidth: true
                  placeholderText: strings.t("label.textPlaceholder")
                  verticalPadding: Style.space(5)
                  onAccepted: {
                    if (root.client && text.length > 0) {
                      var submitted = text
                      root.client.sendText(submitted, function(ok) {
                        if (ok && tvTextField.text === submitted) tvTextField.text = ""
                      })
                    }
                    keyCatcher.forceActiveFocus()
                  }
                }

                Button {
                  iconText: "󰁮"
                  tooltipText: "Backspace on TV"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("backspace", "Backspace")
                }

                Button {
                  iconText: "󰒊"
                  tooltipText: strings.t("action.send")
                  bordered: true
                  onClicked: {
                    if (root.client && tvTextField.text.length > 0) {
                      var submitted = tvTextField.text
                      root.client.sendText(submitted, function(ok) {
                        if (ok && tvTextField.text === submitted) tvTextField.text = ""
                      })
                    }
                    keyCatcher.forceActiveFocus()
                  }
                }
              }

              // Top Hardware Row: Power/Sleep · Alexa Voice · Bluetooth/Settings · Find Remote
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  iconText: "󰐥"
                  text: strings.t("action.power")
                  tooltipText: "Sleep / Power (P)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("sleep", "Sleep")
                }

                Button {
                  Layout.fillWidth: true
                  iconText: "󰍬"
                  text: (root.client && root.client.voiceActive) ? strings.t("action.voiceStop") : strings.t("action.voice")
                  tooltipText: "Push-to-talk Alexa Voice"
                  bordered: true
                  active: root.client ? root.client.voiceActive : false
                  accent: (root.client && root.client.voiceActive) ? root.urgentColor : root.accentColor
                  onClicked: if (root.client) root.client.toggleVoice()
                }

                Button {
                  Layout.fillWidth: true
                  iconText: "󰋋"
                  text: strings.t("action.settings")
                  tooltipText: "Fire TV Settings / Bluetooth"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("settings", "Settings")
                }

                Button {
                  Layout.fillWidth: true
                  iconText: "󰂞"
                  tooltipText: strings.t("action.ring") + " (R)"
                  bordered: true
                  onClicked: if (root.client) root.client.ringRemotes()
                }
              }

              // D-Pad Ring + Center Select
              Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: Style.space(156)
                color: root.cardTint
                border.width: 1
                border.color: root.borderTint
                radius: Style.cornerRadius

                GridLayout {
                  anchors.centerIn: parent
                  columns: 3
                  rowSpacing: Style.space(6)
                  columnSpacing: Style.space(6)

                  Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }
                  Button {
                    Layout.preferredWidth: Style.space(58)
                    Layout.preferredHeight: Style.space(42)
                    iconText: "󰅃"
                    tooltipText: "Up"
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("dpad_up", "Up")
                  }
                  Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }

                  Button {
                    Layout.preferredWidth: Style.space(52)
                    Layout.preferredHeight: Style.space(46)
                    iconText: "󰅁"
                    tooltipText: "Left"
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("dpad_left", "Left")
                  }
                  Button {
                    Layout.preferredWidth: Style.space(62)
                    Layout.preferredHeight: Style.space(46)
                    text: strings.t("action.select")
                    tooltipText: "Select / OK (Enter)"
                    bordered: true
                    selected: true
                    onClicked: if (root.client) root.client.sendKey("select", "OK")
                  }
                  Button {
                    Layout.preferredWidth: Style.space(52)
                    Layout.preferredHeight: Style.space(46)
                    iconText: "󰅂"
                    tooltipText: "Right"
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("dpad_right", "Right")
                  }

                  Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }
                  Button {
                    Layout.preferredWidth: Style.space(58)
                    Layout.preferredHeight: Style.space(42)
                    iconText: "󰅀"
                    tooltipText: "Down"
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("dpad_down", "Down")
                  }
                  Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }
                }
              }

              // Core Navigation: Back · Home · Menu
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  iconText: "󰁍"
                  text: strings.t("action.back")
                  tooltipText: "Back (Backspace)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("back", "Back")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰋜"
                  text: strings.t("action.home")
                  tooltipText: "Home (H)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("home", "Home")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰍜"
                  text: strings.t("action.menu")
                  tooltipText: "Menu / Options (M)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("menu", "Menu")
                }
              }

              // Media Transport: Prev · Rewind · Play/Pause · Fast Forward · Next
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(4)

                Button {
                  Layout.fillWidth: true
                  iconText: "󰒮"
                  tooltipText: strings.t("action.previous")
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("previous", "Previous")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰑟"
                  tooltipText: strings.t("action.rewind") + " ([)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("rewind", "Rewind")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰐎"
                  tooltipText: strings.t("action.playPause") + " (Space)"
                  bordered: true
                  selected: true
                  onClicked: if (root.client) root.client.sendKey("play_pause", "Play/Pause")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰈑"
                  tooltipText: strings.t("action.fastForward") + " (])"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("fast_forward", "Fast Forward")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰒭"
                  tooltipText: strings.t("action.next")
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("next", "Next")
                }
              }

              // TV Volume & Live Guide: Vol- · Mute · Vol+ · Guide
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  iconText: "󰖀"
                  text: strings.t("action.volDown")
                  tooltipText: "Volume Down (-)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("volume_down", "Vol -")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰖁"
                  text: strings.t("action.mute")
                  tooltipText: "Mute (0)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("mute", "Mute")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰕾"
                  text: strings.t("action.volUp")
                  tooltipText: "Volume Up (+)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("volume_up", "Vol +")
                }
                Button {
                  Layout.fillWidth: true
                  iconText: "󰔃"
                  text: strings.t("action.guide")
                  tooltipText: "Live TV Guide (G)"
                  bordered: true
                  onClicked: if (root.client) root.client.sendKey("guide", "Guide")
                }
              }

              // Pro Programmable Buttons (1 & 2)
              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  property var slot: root._proSlot(0)
                  text: "1 · " + (slot ? root.client.sanitizeMarkup(slot.label) : "—")
                  tooltipText: "Pro Button 1 (reassign in Apps tab)"
                  bordered: true
                  onClicked: root.triggerProButton(slot)
                }

                Button {
                  Layout.fillWidth: true
                  property var slot: root._proSlot(1)
                  text: "2 · " + (slot ? root.client.sanitizeMarkup(slot.label) : "—")
                  tooltipText: "Pro Button 2 (reassign in Apps tab)"
                  bordered: true
                  onClicked: root.triggerProButton(slot)
                }
              }

              // 4 Preset Streaming App Shortcuts
              GridLayout {
                Layout.fillWidth: true
                columns: 2
                rowSpacing: Style.space(4)
                columnSpacing: Style.space(6)

                Repeater {
                  model: 4
                  delegate: Button {
                    required property int index
                    readonly property var appSlot: root._presetSlot(index)
                    Layout.fillWidth: true
                    iconText: appSlot ? String(appSlot.icon || "󰀻") : "󰀻"
                    text: appSlot ? root.client.sanitizeMarkup(appSlot.name) : "—"
                    bordered: true
                    onClicked: {
                      if (appSlot && root.client) {
                        root.client.launchApp(appSlot.package, appSlot.name)
                      }
                    }
                  }
                }
              }

              Item { Layout.fillHeight: true }
            }

            // ======================== TAB 2: APPS ========================
            ColumnLayout {
              Layout.fillWidth: true
              Layout.fillHeight: true
              visible: root.activeTab === "apps"
              spacing: Style.spacing.xs

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                TextField {
                  id: appSearchField
                  Layout.fillWidth: true
                  placeholderText: strings.t("label.appSearchPlaceholder")
                  verticalPadding: Style.space(5)
                  onTextChanged: root.appFilter = text
                }

                Button {
                  iconText: "󰑐"
                  tooltipText: strings.t("action.refreshApps")
                  bordered: true
                  onClicked: if (root.client) root.client.fetchApps()
                }
              }

              Button {
                Layout.fillWidth: true
                visible: root.appFilter.trim().indexOf(".") > 0
                text: strings.t("label.customLaunch").arg(root.client ? root.client.sanitizeMarkup(root.appFilter.trim()) : "")
                iconText: "󰐊"
                bordered: true
                selected: true
                onClicked: {
                  if (root.client) root.client.launchApp(root.appFilter.trim(), root.appFilter.trim())
                }
              }

              ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: Style.space(4)
                model: root.filteredApps

                delegate: Rectangle {
                  required property var modelData
                  width: ListView.view.width
                  height: Style.space(44)
                  radius: Style.cornerRadius
                  color: root.cardTint
                  border.width: 1
                  border.color: root.borderTint

                  RowLayout {
                    anchors.fill: parent
                    anchors.margins: Style.space(6)
                    spacing: Style.space(6)

                    ColumnLayout {
                      Layout.fillWidth: true
                      spacing: 0

                      PlainText {
                        Layout.fillWidth: true
                        text: String(modelData.name || modelData.package || "")
                        font.bold: true
                        elide: Text.ElideRight
                      }

                      PlainText {
                        Layout.fillWidth: true
                        text: String(modelData.package || "")
                        font.pixelSize: Style.font.caption
                        color: root.mutedFg
                        elide: Text.ElideRight
                      }
                    }

                    Button {
                      text: "1"
                      tooltipText: "Bind to Pro Button 1"
                      bordered: true
                      onClicked: {
                        if (root.client) {
                          root.client.saveBinding("btn1", modelData.name || modelData.package, "app", modelData.package)
                        }
                      }
                    }

                    Button {
                      text: "2"
                      tooltipText: "Bind to Pro Button 2"
                      bordered: true
                      onClicked: {
                        if (root.client) {
                          root.client.saveBinding("btn2", modelData.name || modelData.package, "app", modelData.package)
                        }
                      }
                    }

                    Button {
                      iconText: "󰐊"
                      tooltipText: "Launch"
                      bordered: true
                      selected: true
                      onClicked: {
                        if (root.client) {
                          root.client.launchApp(modelData.package, modelData.name)
                        }
                      }
                    }
                  }
                }
              }
            }

            // ======================== TAB 3: DEVICES ========================
            ColumnLayout {
              Layout.fillWidth: true
              Layout.fillHeight: true
              visible: root.activeTab === "devices"
              spacing: Style.spacing.xs

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(6)

                Button {
                  Layout.fillWidth: true
                  iconText: "󰑐"
                  text: (root.client && root.client.discovering) ? "Scanning…" : strings.t("action.scan")
                  bordered: true
                  selected: true
                  onClicked: if (root.client) root.client.discoverDevices()
                }

                Button {
                  iconText: "󰻏"
                  text: strings.t("action.wake")
                  tooltipText: "Wake Fire TV Remote service (DIAL)"
                  bordered: true
                  onClicked: if (root.client) root.client.wakeDevice()
                }
              }

              RowLayout {
                Layout.fillWidth: true
                spacing: Style.space(4)

                TextField {
                  id: hostField
                  Layout.fillWidth: true
                  placeholderText: strings.t("label.hostPlaceholder")
                  verticalPadding: Style.space(5)
                }

                TextField {
                  id: aliasField
                  Layout.preferredWidth: Style.space(105)
                  placeholderText: strings.t("label.namePlaceholder")
                  verticalPadding: Style.space(5)
                }

                Button {
                  text: strings.t("action.add")
                  bordered: true
                  onClicked: {
                    if (root.client && hostField.text.trim()) {
                      root.client.addDevice(hostField.text, aliasField.text)
                      hostField.text = ""
                      aliasField.text = ""
                    }
                  }
                }
              }

              RowLayout {
                Layout.fillWidth: true
                visible: root.client && root.client.hasDevice
                PlainText {
                  Layout.fillWidth: true
                  text: root.client ? ("REST: " + (root.client.restTrusted ? "trust configured" : "trust needed") + " · Voice: " + (root.client.voiceTrusted ? "trust configured" : "trust needed")) : ""
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                }
                Button {
                  text: "Trust setup"
                  bordered: true
                  onClicked: trustHelp.visible = !trustHelp.visible
                }
              }

              ColumnLayout {
                id: trustHelp
                visible: false
                Layout.fillWidth: true
                PlainText {
                  Layout.fillWidth: true
                  wrapMode: Text.Wrap
                  font.pixelSize: Style.font.caption
                  text: "In a terminal, run the executable below with 'fingerprint'. Compare with an independently authenticated fingerprint before running 'trust-device --sha256 <fingerprint>'. Repeat both with --voice. Network observation alone is not proof. Existing paired devices also need trust."
                }
                PlainText {
                  Layout.fillWidth: true
                  wrapMode: Text.WrapAnywhere
                  font.pixelSize: Style.font.caption
                  text: root.client ? root.client.backendBin : ""
                }
              }

              ListView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: Style.space(6)
                model: root.client ? root.client.devices : []

                delegate: Rectangle {
                  required property var modelData
                  readonly property bool isCurrent: root.client && root.client.activeDeviceId === modelData.id
                  width: ListView.view.width
                  height: Style.space(72)
                  radius: Style.cornerRadius
                  color: root.cardTint
                  border.width: 1
                  border.color: isCurrent ? root.accentColor : root.borderTint

                  ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Style.space(8)
                    spacing: Style.space(4)

                    RowLayout {
                      Layout.fillWidth: true
                      spacing: Style.space(6)

                      PlainText {
                        Layout.fillWidth: true
                        text: String(modelData.name || modelData.host || "")
                        font.bold: true
                        elide: Text.ElideRight
                      }

                      PlainText {
                        text: modelData.paired ? strings.t("label.pairedBadge") : strings.t("label.needsPairBadge")
                        font.pixelSize: Style.font.caption
                        color: modelData.paired ? root.accentColor : root.urgentColor
                      }
                    }

                    RowLayout {
                      Layout.fillWidth: true
                      spacing: Style.space(4)

                      PlainText {
                        Layout.fillWidth: true
                        text: String((modelData.modelLabel || "Fire TV") + " · " + modelData.host)
                        font.pixelSize: Style.font.caption
                        color: root.mutedFg
                        elide: Text.ElideRight
                      }

                      Button {
                        visible: !isCurrent
                        text: strings.t("action.use")
                        bordered: true
                        onClicked: if (root.client) root.client.selectDevice(modelData.id)
                      }

                      Button {
                        text: modelData.paired ? strings.t("action.rePair") : strings.t("action.pair")
                        bordered: true
                        onClicked: {
                          if (root.client) {
                            if (!isCurrent) root.client.selectDevice(modelData.id)
                            root.client.startPairing()
                          }
                        }
                      }

                      Button {
                        visible: modelData.paired === true
                        text: strings.t("action.unpair")
                        bordered: true
                        onClicked: {
                          if (root.client) {
                            if (!isCurrent) root.client.selectDevice(modelData.id)
                            root.client.unpairDevice()
                          }
                        }
                      }

                      Button {
                        iconText: "󰆴"
                        tooltipText: strings.t("action.remove")
                        bordered: true
                        onClicked: if (root.client) root.client.removeDevice(modelData.id)
                      }
                    }
                  }
                }
              }
            }

            // --- Footer Status Line ---
            PlainText {
              Layout.fillWidth: true
              text: {
                if (root.client && root.client.errorMessage) return root.client.errorMessage
                if (root.client && root.client.statusMessage) return root.client.statusMessage
                if (!root.client || !root.client.hasDevice) return strings.t("status.noDevice")
                if (!root.client.isPaired) return strings.t("status.unpaired")
                return strings.t("label.hotkeys")
              }
              font.pixelSize: Style.font.caption
              color: (root.client && root.client.errorMessage) ? root.urgentColor : root.mutedFg
              elide: Text.ElideRight
            }
          }
        }
      }
    }
  }
}
