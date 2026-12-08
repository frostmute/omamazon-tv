pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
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
  property string targetSlot: "btn1"  // "btn1" | "btn2" | "preset0".."preset3"
  property string appFilter: ""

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
      if (root.client.hasDevice && root.client.isPaired) {
        root.client.fetchDeviceInfo()
        if (root.client.apps.length === 0) {
          root.client.fetchApps()
        }
      }
    }
  }

  readonly property var filteredApps: {
    var list = (root.client && root.client.apps) ? root.client.apps : []
    var q = root.appFilter.trim().toLowerCase()
    if (!q) return list
    var out = []
    for (let i = 0; i < list.length; i++) {
      const item = list[i]
      if (!item) continue
      const n = String(item.name || "").toLowerCase()
      const p = String(item.package || "").toLowerCase()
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

  function openShortcutPicker(slotId) {
    root.targetSlot = slotId
    root.activeTab = "apps"
    if (root.client && root.client.apps.length === 0) {
      root.client.fetchApps()
    }
  }

  function slotDisplayName(slotId) {
    if (slotId === "btn1") return strings.t("label.slotPro").arg(Commons.I18n.formatNumber(1))
    if (slotId === "btn2") return strings.t("label.slotPro").arg(Commons.I18n.formatNumber(2))
    if (slotId && slotId.indexOf("preset") === 0) {
      const n = parseInt(slotId.slice(6), 10)
      if (!isNaN(n)) return strings.t("label.slotQuick").arg(Commons.I18n.formatNumber(n + 1))
    }
    return slotId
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
    contentWidth: panel.fittedContentWidth(Style.space(376))
    contentHeight: panel.fittedContentHeight(
      panel.loadedContent ? panel.loadedContent.desiredContentHeight : Style.space(610)
    )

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

        readonly property real desiredContentHeight: {
          var chrome = headerRow.implicitHeight + tabRow.implicitHeight + footerText.implicitHeight
            + Style.spacing.sm * 2 + Style.spacing.sm * 3
          if (trustBanner.visible) chrome += trustBanner.implicitHeight + Style.spacing.sm
          if (pinBanner.visible) chrome += pinBanner.implicitHeight + Style.spacing.sm
          if (root.activeTab === "remote") return chrome + remoteCol.implicitHeight
          return Math.max(Style.space(580), chrome + Style.space(420))
        }

        Component.onCompleted: {
          panel.focusTarget = keyCatcher
        }

        Connections {
          target: root.client
          function onPairingPromptOpenChanged() {
            if (root.client && root.client.pairingPromptOpen && root.opened) {
              Qt.callLater(function() { pinField.forceActiveFocus() })
            }
          }
        }

        Item {
          id: keyCatcher
          anchors.fill: parent
          focus: true
          Keys.priority: Keys.BeforeItem

          Keys.onPressed: function(event) {
            if (cardRoot.editorFocused) {
              if (event.key === Qt.Key_Escape) {
                keyCatcher.forceActiveFocus()
                event.accepted = true
              }
              return
            }

            if (event.key === Qt.Key_Escape) {
              root.close()
              event.accepted = true
              return
            }

            if (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab) {
              const dir = ((event.modifiers & Qt.ShiftModifier) || event.key === Qt.Key_Backtab) ? -1 : 1
              const order = ["remote", "apps", "devices"]
              const idx = order.indexOf(root.activeTab)
              const next = (idx + dir + order.length) % order.length
              root.activeTab = order[next]
              if (root.activeTab === "apps" && root.client && root.client.apps.length === 0) {
                root.client.fetchApps()
              }
              event.accepted = true
              return
            }

            if (root.activeTab !== "remote" || !root.client) return

            if (event.key === Qt.Key_Up) {
              root.client.sendKey("dpad_up", strings.t("action.up"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Down) {
              root.client.sendKey("dpad_down", strings.t("action.down"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Left) {
              root.client.sendKey("dpad_left", strings.t("action.left"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Right) {
              root.client.sendKey("dpad_right", strings.t("action.right"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
              root.client.sendKey("select", strings.t("action.select"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Backspace) {
              root.client.sendKey("back", strings.t("action.back"))
              event.accepted = true
              return
            }
            if (event.key === Qt.Key_Space) {
              root.client.sendKey("play_pause", strings.t("action.playPause"))
              event.accepted = true
              return
            }

            if (event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) return
            var t = event.text
            if (!t) return
            if (t === "h" || t === "H") {
              root.client.sendKey("home", strings.t("action.home"))
              event.accepted = true
            } else if (t === "m" || t === "M") {
              root.client.sendKey("menu", strings.t("action.menu"))
              event.accepted = true
            } else if (t === "g" || t === "G") {
              root.client.sendKey("guide", strings.t("action.guide"))
              event.accepted = true
            } else if (t === "+" || t === "=") {
              root.client.sendKey("volume_up", strings.t("action.volUp"))
              event.accepted = true
            } else if (t === "-") {
              root.client.sendKey("volume_down", strings.t("action.volDown"))
              event.accepted = true
            } else if (t === "0") {
              root.client.sendKey("mute", strings.t("action.mute"))
              event.accepted = true
            } else if (t === "p" || t === "P") {
              root.client.sendKey("sleep", strings.t("action.power"))
              event.accepted = true
            } else if (t === "r" || t === "R") {
              root.client.ringRemotes()
              event.accepted = true
            } else if (t === "[") {
              root.client.sendKey("rewind", strings.t("action.rewind"))
              event.accepted = true
            } else if (t === "]") {
              root.client.sendKey("fast_forward", strings.t("action.fastForward"))
              event.accepted = true
            } else if (t === "/") {
              tvTextField.forceActiveFocus()
              event.accepted = true
            }
          }

          ColumnLayout {
            anchors.fill: parent
            anchors.margins: Style.spacing.sm
            spacing: Style.spacing.sm

            // --- Header ---
            RowLayout {
              id: headerRow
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
                    ? root.client.activeName
                    : strings.t("plugin.title")
                  font.bold: true
                  elide: Text.ElideRight
                }

                PlainText {
                  Layout.fillWidth: true
                  text: (root.client && root.client.hasDevice)
                    ? (root.client.activeModel + " · " + root.client.sanitizeMarkup(root.client.activeDevice.host))
                    : strings.t("bar.noDevice")
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                  elide: Text.ElideRight
                }
              }

              Button {
                visible: root.client && root.client.hasDevice && !root.client.isPaired
                text: strings.t("action.pair")
                iconText: "󰌆"
                bordered: true
                accent: root.accentColor
                onClicked: if (root.client) root.client.startPairing()
              }

              Button {
                visible: root.client && root.client.hasDevice && root.client.isPaired
                  && (!root.client.restTrusted || !root.client.voiceTrusted)
                text: strings.t("action.trust")
                iconText: "󰌆"
                bordered: true
                selected: true
                onClicked: if (root.client) root.client.requestTrustReview(false)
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
                  && root.client.restTrusted && root.client.voiceTrusted
                radius: height / 2
                color: Qt.rgba(root.accentColor.r, root.accentColor.g, root.accentColor.b, 0.18)
                border.width: 1
                border.color: Qt.rgba(root.accentColor.r, root.accentColor.g, root.accentColor.b, 0.45)
                implicitWidth: pairedLbl.implicitWidth + Style.space(12)
                implicitHeight: pairedLbl.implicitHeight + Style.space(4)

                PlainText {
                  id: pairedLbl
                  anchors.centerIn: parent
                  text: strings.t("label.pairedBadge")
                  font.pixelSize: Style.font.caption
                  color: root.accentColor
                }
              }
            }

            // --- Tab Bar ---
            RowLayout {
              id: tabRow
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

            // --- Inline Certificate Trust Confirmation Banner ---
            Rectangle {
              id: trustBanner
              Layout.fillWidth: true
              visible: root.client && root.client.trustPromptOpen
              color: root.cardTint
              border.width: 1
              border.color: root.accentColor
              radius: Style.cornerRadius
              implicitHeight: trustCol.implicitHeight + Style.space(16)

              ColumnLayout {
                id: trustCol
                anchors.fill: parent
                anchors.margins: Style.space(8)
                spacing: Style.space(6)

                PlainText {
                  Layout.fillWidth: true
                  text: strings.t("status.confirmFingerprint")
                  font.pixelSize: Style.font.caption
                  font.bold: true
                  wrapMode: Text.WordWrap
                }

                PlainText {
                  Layout.fillWidth: true
                  text: {
                    if (!root.client) return ""
                    var rest = root.client.formatFingerprint(root.client.pendingRestFingerprint)
                    var voice = root.client.formatFingerprint(root.client.pendingVoiceFingerprint)
                    if (!voice || voice === rest) {
                      return strings.t("label.fingerprintBoth").arg(rest)
                    }
                    return strings.t("label.fingerprintSplit").arg(rest).arg(voice)
                  }
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                  wrapMode: Text.WrapAnywhere
                }

                RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(6)

                  Button {
                    Layout.fillWidth: true
                    text: (root.client && root.client.trustPairAfter)
                      ? strings.t("action.trustAndPair")
                      : strings.t("action.confirmTrust")
                    bordered: true
                    selected: true
                    onClicked: if (root.client) root.client.confirmPendingTrust()
                  }

                  Button {
                    text: strings.t("action.cancel")
                    bordered: true
                    onClicked: if (root.client) root.client.cancelTrustPrompt()
                  }
                }
              }
            }

            // --- Inline PIN Pairing Banner ---
            Rectangle {
              id: pinBanner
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
                      keyCatcher.forceActiveFocus()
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
                      keyCatcher.forceActiveFocus()
                    }
                  }

                  Button {
                    text: strings.t("action.cancel")
                    bordered: true
                    onClicked: {
                      if (root.client) root.client.pairingPromptOpen = false
                      pinField.text = ""
                      keyCatcher.forceActiveFocus()
                    }
                  }
                }
              }
            }

            // ======================== TAB 1: REMOTE ========================
            Flickable {
              Layout.fillWidth: true
              Layout.fillHeight: true
              visible: root.activeTab === "remote"
              clip: true
              contentWidth: width
              contentHeight: remoteCol.implicitHeight
              boundsBehavior: Flickable.StopAtBounds

              ColumnLayout {
                id: remoteCol
                width: parent.width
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
                        const submitted = text
                        root.client.sendText(submitted, function(ok) {
                          if (ok && tvTextField.text === submitted) tvTextField.text = ""
                        })
                      }
                      keyCatcher.forceActiveFocus()
                    }
                  }

                  Button {
                    iconText: "󰁮"
                    tooltipText: strings.t("tooltip.backspace")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("backspace", strings.t("action.backspace"))
                  }

                  Button {
                    iconText: "󰒊"
                    tooltipText: strings.t("action.send")
                    bordered: true
                    onClicked: {
                      if (root.client && tvTextField.text.length > 0) {
                        const submitted = tvTextField.text
                        root.client.sendText(submitted, function(ok) {
                          if (ok && tvTextField.text === submitted) tvTextField.text = ""
                        })
                      }
                      keyCatcher.forceActiveFocus()
                    }
                  }
                }

                // Top Hardware Row: Power/Sleep · Alexa Voice · Settings · Find Remote
                RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(6)

                  Button {
                    Layout.fillWidth: true
                    iconText: "󰐥"
                    text: strings.t("action.power")
                    tooltipText: strings.t("tooltip.power")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("sleep", strings.t("action.power"))
                  }

                  Button {
                    Layout.fillWidth: true
                    iconText: "󰍬"
                    text: (root.client && root.client.voiceActive) ? strings.t("action.voiceStop") : strings.t("action.voice")
                    tooltipText: strings.t("tooltip.voice")
                    bordered: true
                    active: root.client ? root.client.voiceActive : false
                    accent: (root.client && root.client.voiceActive) ? root.urgentColor : root.accentColor
                    onClicked: if (root.client) root.client.toggleVoice()
                  }

                  Button {
                    Layout.fillWidth: true
                    iconText: "󰋋"
                    text: strings.t("action.settings")
                    tooltipText: strings.t("tooltip.settings")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("settings", strings.t("action.settings"))
                  }

                  Button {
                    Layout.fillWidth: true
                    iconText: "󰂞"
                    tooltipText: strings.t("tooltip.ring")
                    bordered: true
                    onClicked: if (root.client) root.client.ringRemotes()
                  }
                }

                // D-Pad Ring + Center Select (physical left/right orientation preserved in RTL)
                Rectangle {
                  Layout.fillWidth: true
                  Layout.preferredHeight: Style.space(156)
                  color: root.cardTint
                  border.width: 1
                  border.color: root.borderTint
                  radius: Style.cornerRadius

                  GridLayout {
                    anchors.centerIn: parent
                    LayoutMirroring.enabled: false
                    LayoutMirroring.childrenInherit: true
                    columns: 3
                    rowSpacing: Style.space(6)
                    columnSpacing: Style.space(6)

                    Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }
                    Button {
                      Layout.preferredWidth: Style.space(58)
                      Layout.preferredHeight: Style.space(42)
                      iconText: "󰅃"
                      tooltipText: strings.t("tooltip.up")
                      bordered: true
                      onClicked: if (root.client) root.client.sendKey("dpad_up", strings.t("action.up"))
                    }
                    Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }

                    Button {
                      Layout.preferredWidth: Style.space(52)
                      Layout.preferredHeight: Style.space(46)
                      iconText: "󰅁"
                      tooltipText: strings.t("tooltip.left")
                      bordered: true
                      onClicked: if (root.client) root.client.sendKey("dpad_left", strings.t("action.left"))
                    }
                    Button {
                      Layout.preferredWidth: Style.space(62)
                      Layout.preferredHeight: Style.space(46)
                      text: strings.t("action.select")
                      tooltipText: strings.t("tooltip.select")
                      bordered: true
                      selected: true
                      onClicked: if (root.client) root.client.sendKey("select", strings.t("action.select"))
                    }
                    Button {
                      Layout.preferredWidth: Style.space(52)
                      Layout.preferredHeight: Style.space(46)
                      iconText: "󰅂"
                      tooltipText: strings.t("tooltip.right")
                      bordered: true
                      onClicked: if (root.client) root.client.sendKey("dpad_right", strings.t("action.right"))
                    }

                    Item { Layout.preferredWidth: Style.space(52); Layout.preferredHeight: Style.space(42) }
                    Button {
                      Layout.preferredWidth: Style.space(58)
                      Layout.preferredHeight: Style.space(42)
                      iconText: "󰅀"
                      tooltipText: strings.t("tooltip.down")
                      bordered: true
                      onClicked: if (root.client) root.client.sendKey("dpad_down", strings.t("action.down"))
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
                    iconText: Commons.I18n.rightToLeft ? "󰁔" : "󰁍"
                    text: strings.t("action.back")
                    tooltipText: strings.t("tooltip.back")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("back", strings.t("action.back"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰋜"
                    text: strings.t("action.home")
                    tooltipText: strings.t("tooltip.home")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("home", strings.t("action.home"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰍜"
                    text: strings.t("action.menu")
                    tooltipText: strings.t("tooltip.menu")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("menu", strings.t("action.menu"))
                  }
                }

                // Media Transport: Prev · Rewind · Play/Pause · Fast Forward · Next
                RowLayout {
                  Layout.fillWidth: true
                  LayoutMirroring.enabled: false
                  LayoutMirroring.childrenInherit: true
                  spacing: Style.space(4)

                  Button {
                    Layout.fillWidth: true
                    iconText: "󰒮"
                    tooltipText: strings.t("tooltip.previous")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("previous", strings.t("action.previous"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰑟"
                    tooltipText: strings.t("tooltip.rewind")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("rewind", strings.t("action.rewind"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰐎"
                    tooltipText: strings.t("tooltip.playPause")
                    bordered: true
                    selected: true
                    onClicked: if (root.client) root.client.sendKey("play_pause", strings.t("action.playPause"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰈑"
                    tooltipText: strings.t("tooltip.fastForward")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("fast_forward", strings.t("action.fastForward"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰒭"
                    tooltipText: strings.t("tooltip.next")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("next", strings.t("action.next"))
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
                    tooltipText: (root.client && !root.client.volumeSupported)
                      ? strings.t("tooltip.volumeUnsupported")
                      : strings.t("tooltip.volDown")
                    opacity: (!root.client || root.client.volumeSupported) ? 1.0 : 0.5
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("volume_down", strings.t("action.volDown"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰖁"
                    text: strings.t("action.mute")
                    tooltipText: (root.client && !root.client.volumeSupported)
                      ? strings.t("tooltip.volumeUnsupported")
                      : strings.t("tooltip.mute")
                    opacity: (!root.client || root.client.volumeSupported) ? 1.0 : 0.5
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("mute", strings.t("action.mute"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰕾"
                    text: strings.t("action.volUp")
                    tooltipText: (root.client && !root.client.volumeSupported)
                      ? strings.t("tooltip.volumeUnsupported")
                      : strings.t("tooltip.volUp")
                    opacity: (!root.client || root.client.volumeSupported) ? 1.0 : 0.5
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("volume_up", strings.t("action.volUp"))
                  }
                  Button {
                    Layout.fillWidth: true
                    iconText: "󰔃"
                    text: strings.t("action.guide")
                    tooltipText: strings.t("tooltip.guide")
                    bordered: true
                    onClicked: if (root.client) root.client.sendKey("guide", strings.t("action.guide"))
                  }
                }

                // Pro Programmable Buttons (1 & 2)
                RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(6)

                  Button {
                    Layout.fillWidth: true
                    property var slot: root._proSlot(0)
                    text: Commons.I18n.formatNumber(1) + " · " + (slot && root.client ? root.client.sanitizeMarkup(slot.label) : "—")
                    tooltipText: strings.t("tooltip.proButton").arg(Commons.I18n.formatNumber(1))
                    bordered: true
                    onClicked: root.triggerProButton(slot)
                    onRightClicked: root.openShortcutPicker("btn1")
                  }

                  Button {
                    Layout.fillWidth: true
                    property var slot: root._proSlot(1)
                    text: Commons.I18n.formatNumber(2) + " · " + (slot && root.client ? root.client.sanitizeMarkup(slot.label) : "—")
                    tooltipText: strings.t("tooltip.proButton").arg(Commons.I18n.formatNumber(2))
                    bordered: true
                    onClicked: root.triggerProButton(slot)
                    onRightClicked: root.openShortcutPicker("btn2")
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
                      id: presetBtn
                      required property int index
                      readonly property var appSlot: root._presetSlot(presetBtn.index)
                      Layout.fillWidth: true
                      iconText: appSlot ? String(appSlot.icon || "󰀻") : "󰀻"
                      text: appSlot && root.client ? root.client.sanitizeMarkup(appSlot.name) : "—"
                      tooltipText: strings.t("tooltip.presetButton").arg(Commons.I18n.formatNumber(presetBtn.index + 1))
                      bordered: true
                      onClicked: {
                        if (appSlot && root.client) {
                          root.client.launchApp(appSlot.package, appSlot.name)
                        }
                      }
                      onRightClicked: root.openShortcutPicker("preset" + presetBtn.index)
                    }
                  }
                }
              }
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
                  onAccepted: {
                    if (!root.client) return
                    const trimmed = root.appFilter.trim()
                    if (trimmed.indexOf(".") > 0 && root.filteredApps.length === 0) {
                      root.client.launchApp(trimmed, trimmed)
                    } else if (root.filteredApps.length === 1) {
                      const only = root.filteredApps[0]
                      root.client.launchApp(only.package, only.name)
                    }
                    keyCatcher.forceActiveFocus()
                  }
                }

                Button {
                  iconText: "󰑐"
                  tooltipText: strings.t("action.refreshApps")
                  bordered: true
                  onClicked: if (root.client) root.client.fetchApps()
                }
              }

              // Shortcut Slot Selector (Pro 1/2 + Quick 1-4)
              ColumnLayout {
                Layout.fillWidth: true
                spacing: Style.space(4)

                PlainText {
                  Layout.fillWidth: true
                  text: strings.t("label.configureShortcut")
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                }

                RowLayout {
                  Layout.fillWidth: true
                  spacing: Style.space(4)

                  Repeater {
                    model: ["btn1", "btn2", "preset0", "preset1", "preset2", "preset3"]
                    delegate: Button {
                      id: slotBtn
                      required property string modelData
                      Layout.fillWidth: true
                      text: root.slotDisplayName(slotBtn.modelData)
                      selected: root.targetSlot === slotBtn.modelData
                      bordered: true
                      horizontalPadding: Style.space(4)
                      verticalPadding: Style.space(3)
                      fontSize: Style.font.caption
                      onClicked: root.targetSlot = slotBtn.modelData
                    }
                  }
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

              Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                PlainText {
                  anchors.centerIn: parent
                  width: parent.width - Style.space(24)
                  visible: root.filteredApps.length === 0
                  text: (root.client && root.client.loadingApps)
                    ? strings.t("label.loadingApps")
                    : strings.t("label.noAppsMatch")
                  color: root.mutedFg
                  horizontalAlignment: Text.AlignHCenter
                  wrapMode: Text.WordWrap
                }

                ListView {
                  anchors.fill: parent
                  visible: root.filteredApps.length > 0
                  clip: true
                  spacing: Style.space(4)
                  model: root.filteredApps

                  delegate: Rectangle {
                    id: appRow
                    required property var modelData
                    width: ListView.view ? ListView.view.width : 0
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
                          text: String(appRow.modelData.name || appRow.modelData.package || "")
                          font.bold: true
                          elide: Text.ElideRight
                        }

                        PlainText {
                          Layout.fillWidth: true
                          text: String(appRow.modelData.package || "")
                          font.pixelSize: Style.font.caption
                          color: root.mutedFg
                          elide: Text.ElideRight
                        }
                      }

                      Button {
                        iconText: "󰐃"
                        text: root.slotDisplayName(root.targetSlot)
                        tooltipText: strings.t("tooltip.assignSelected").arg(root.slotDisplayName(root.targetSlot))
                        bordered: true
                        onClicked: {
                          if (root.client) {
                            root.client.saveBinding(
                              root.targetSlot,
                              appRow.modelData.name || appRow.modelData.package,
                              "app",
                              appRow.modelData.package
                            )
                          }
                        }
                      }

                      Button {
                        iconText: "󰐊"
                        tooltipText: strings.t("action.launch")
                        bordered: true
                        selected: true
                        onClicked: {
                          if (root.client) {
                            root.client.launchApp(appRow.modelData.package, appRow.modelData.name)
                          }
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
                  text: (root.client && root.client.discovering) ? strings.t("action.scanning") : strings.t("action.scan")
                  bordered: true
                  selected: true
                  onClicked: if (root.client) root.client.discoverDevices()
                }

                Button {
                  iconText: "󰻏"
                  text: strings.t("action.wake")
                  tooltipText: strings.t("tooltip.wake")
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
                  onAccepted: {
                    if (root.client && hostField.text.trim()) {
                      root.client.addDevice(hostField.text, aliasField.text)
                      hostField.text = ""
                      aliasField.text = ""
                    }
                    keyCatcher.forceActiveFocus()
                  }
                }

                TextField {
                  id: aliasField
                  Layout.preferredWidth: Style.space(105)
                  placeholderText: strings.t("label.namePlaceholder")
                  verticalPadding: Style.space(5)
                  onAccepted: {
                    if (root.client && hostField.text.trim()) {
                      root.client.addDevice(hostField.text, aliasField.text)
                      hostField.text = ""
                      aliasField.text = ""
                    }
                    keyCatcher.forceActiveFocus()
                  }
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
                    keyCatcher.forceActiveFocus()
                  }
                }
              }

              RowLayout {
                Layout.fillWidth: true
                visible: root.client && root.client.hasDevice
                PlainText {
                  Layout.fillWidth: true
                  text: root.client
                    ? strings.t("label.trustStatus")
                        .arg(root.client.restTrusted ? strings.t("label.trustConfigured") : strings.t("label.trustNeeded"))
                        .arg(root.client.voiceTrusted ? strings.t("label.trustConfigured") : strings.t("label.trustNeeded"))
                    : ""
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                }
                Button {
                  visible: root.client && (!root.client.restTrusted || !root.client.voiceTrusted)
                  text: strings.t("action.trust")
                  bordered: true
                  selected: true
                  onClicked: if (root.client) root.client.requestTrustReview(false)
                }
                Button {
                  text: strings.t("action.trustSetup")
                  bordered: true
                  onClicked: trustHelp.visible = !trustHelp.visible
                }
              }

              RowLayout {
                Layout.fillWidth: true
                visible: root.client && root.client.hasDevice
                PlainText {
                  Layout.fillWidth: true
                  text: root.client
                    ? strings.t("label.adbStatus").arg(
                        root.client.adbEnabled
                          ? strings.t("label.adbEnabled").arg(root.client.adbSerial)
                          : strings.t("label.adbDisabled")
                      )
                    : ""
                  font.pixelSize: Style.font.caption
                  color: root.mutedFg
                  elide: Text.ElideRight
                }
                Button {
                  text: (root.client && root.client.adbEnabled)
                    ? strings.t("action.disableAdb")
                    : strings.t("action.enableAdb")
                  bordered: true
                  onClicked: if (root.client) root.client.setAdbFallback(!root.client.adbEnabled)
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
                  text: strings.t("label.trustHelpBody")
                }
                PlainText {
                  Layout.fillWidth: true
                  wrapMode: Text.WrapAnywhere
                  font.pixelSize: Style.font.caption
                  text: root.client ? root.client.backendBin : ""
                }
              }

              Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                PlainText {
                  anchors.centerIn: parent
                  width: parent.width - Style.space(24)
                  visible: !root.client || root.client.devices.length === 0
                  text: strings.t("label.noDevicesList")
                  color: root.mutedFg
                  horizontalAlignment: Text.AlignHCenter
                  wrapMode: Text.WordWrap
                }

                ListView {
                  anchors.fill: parent
                  visible: root.client && root.client.devices.length > 0
                  clip: true
                  spacing: Style.space(6)
                  model: root.client ? root.client.devices : []

                  delegate: Rectangle {
                    id: deviceRow
                    required property var modelData
                    readonly property bool isCurrent: root.client && root.client.activeDeviceId === deviceRow.modelData.id
                    width: ListView.view ? ListView.view.width : 0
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
                          text: String(deviceRow.modelData.name || deviceRow.modelData.host || "")
                          font.bold: true
                          elide: Text.ElideRight
                        }

                        PlainText {
                          text: deviceRow.modelData.paired ? strings.t("label.pairedBadge") : strings.t("label.needsPairBadge")
                          font.pixelSize: Style.font.caption
                          color: deviceRow.modelData.paired ? root.accentColor : root.urgentColor
                        }
                      }

                      RowLayout {
                        Layout.fillWidth: true
                        spacing: Style.space(4)

                        PlainText {
                          Layout.fillWidth: true
                          text: String((deviceRow.modelData.modelLabel || "Fire TV") + " · " + deviceRow.modelData.host)
                          font.pixelSize: Style.font.caption
                          color: root.mutedFg
                          elide: Text.ElideRight
                        }

                        Button {
                          visible: !deviceRow.isCurrent
                          text: strings.t("action.use")
                          bordered: true
                          onClicked: if (root.client) root.client.selectDevice(deviceRow.modelData.id)
                        }

                        Button {
                          text: deviceRow.modelData.paired ? strings.t("action.rePair") : strings.t("action.pair")
                          bordered: true
                          onClicked: {
                            if (root.client) {
                              if (!deviceRow.isCurrent) root.client.selectDevice(deviceRow.modelData.id)
                              root.client.startPairing()
                            }
                          }
                        }

                        Button {
                          visible: deviceRow.modelData.paired === true
                          text: strings.t("action.unpair")
                          bordered: true
                          onClicked: {
                            if (root.client) {
                              if (!deviceRow.isCurrent) root.client.selectDevice(deviceRow.modelData.id)
                              root.client.unpairDevice()
                            }
                          }
                        }

                        Button {
                          iconText: "󰆴"
                          tooltipText: strings.t("action.remove")
                          bordered: true
                          onClicked: if (root.client) root.client.removeDevice(deviceRow.modelData.id)
                        }
                      }
                    }
                  }
                }
              }
            }

            // --- Footer Status Line ---
            PlainText {
              id: footerText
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
              wrapMode: Text.WordWrap
              maximumLineCount: 2
              elide: Text.ElideRight
            }
          }
        }
      }
    }
  }
}
