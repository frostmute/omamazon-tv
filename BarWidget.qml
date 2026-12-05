pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "frostmute.omamazon-tv"

  readonly property bool opened: panelItem ? panelItem.opened === true : false
  function open() { if (panelItem) panelItem.open() }
  function close() { if (panelItem) panelItem.close() }
  function togglePanel() { if (panelItem) panelItem.toggle() }

  readonly property bool popoutSwitchClosing: panelItem ? panelItem.popoutSwitchClosing === true : false
  function closeForPopoutSwitch() { if (panelItem) panelItem.closeForPopoutSwitch() }

  property var panelItem: null

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    panelItem = target
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
    if ("client" in target) target.client = remoteClient
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  RemoteClient {
    id: remoteClient
  }

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  ShellIpc {
    target: "frostmute.omamazon-tv"

    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function discover(): void { remoteClient.discoverDevices() }
    function wake(): void { remoteClient.wakeDevice() }
    function playPause(): void { remoteClient.sendKey("play_pause", "Play/Pause") }
    function home(): void { remoteClient.sendKey("home", "Home") }
    function back(): void { remoteClient.sendKey("back", "Back") }
    function select(): void { remoteClient.sendKey("select", "Select") }
    function volumeUp(): void { remoteClient.sendKey("volume_up", "Vol +") }
    function volumeDown(): void { remoteClient.sendKey("volume_down", "Vol -") }
    function mute(): void { remoteClient.sendKey("mute", "Mute") }
    function power(): void { remoteClient.sendKey("sleep", "Sleep") }
    function ring(): void { remoteClient.ringRemotes() }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰻅"
    slotSize: Style.bar.statusSlot
    active: remoteClient.voiceActive || remoteClient.pairingPromptOpen
    tooltipText: {
      var header = strings.t("bar.tooltipTitle")
      if (!remoteClient.hasDevice) {
        return header + " · " + strings.t("bar.noDevice") + "\n" + strings.t("bar.hints")
      }
      var pairLabel = remoteClient.isPaired ? strings.t("bar.paired") : strings.t("bar.unpaired")
      var stateLine = remoteClient.voiceActive ? (" · " + strings.t("bar.listening")) : ""
      return header + " · " + remoteClient.activeName + " (" + pairLabel + ")" + stateLine + "\n" + strings.t("bar.hints")
    }

    onPressed: function(mouseButton) {
      if (mouseButton === Qt.MiddleButton) {
        remoteClient.sendKey("play_pause", "Play/Pause")
      } else if (mouseButton === Qt.RightButton) {
        if (remoteClient.hasDevice) remoteClient.wakeDevice()
        remoteClient.discoverDevices()
      } else {
        root.togglePanel()
      }
    }
  }

  Rectangle {
    id: statusDot
    visible: remoteClient.hasDevice
    anchors.bottom: button.bottom
    anchors.right: button.right
    anchors.bottomMargin: Style.space(3)
    anchors.rightMargin: Style.space(3)
    width: Style.space(6)
    height: Style.space(6)
    radius: width / 2
    color: remoteClient.voiceActive
      ? Commons.Color.urgent
      : (remoteClient.isPaired ? Commons.Color.accent : Qt.darker(Commons.Color.foreground, 1.5))
    z: 10
  }
}
