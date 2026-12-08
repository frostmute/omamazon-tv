pragma ComponentBehavior: Bound

import QtQuick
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
  function refreshStatus() { remoteClient.refreshStatus() }

  readonly property bool popoutSwitchClosing: panelItem ? panelItem.popoutSwitchClosing === true : false
  readonly property color barForeground: root.bar ? root.bar.barForeground : Commons.Color.foreground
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

  implicitWidth: root.vertical ? root.barSize : button.implicitWidth
  implicitHeight: root.vertical ? button.implicitHeight : root.barSize

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  RemoteClient {
    id: remoteClient
    onStatusMutated: root.broadcast("refreshStatus")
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
    function playPause(): void { remoteClient.sendKey("play_pause", strings.t("action.playPause")) }
    function home(): void { remoteClient.sendKey("home", strings.t("action.home")) }
    function back(): void { remoteClient.sendKey("back", strings.t("action.back")) }
    function select(): void { remoteClient.sendKey("select", strings.t("action.select")) }
    function menu(): void { remoteClient.sendKey("menu", strings.t("action.menu")) }
    function guide(): void { remoteClient.sendKey("guide", strings.t("action.guide")) }
    function volumeUp(): void { remoteClient.sendKey("volume_up", strings.t("action.volUp")) }
    function volumeDown(): void { remoteClient.sendKey("volume_down", strings.t("action.volDown")) }
    function mute(): void { remoteClient.sendKey("mute", strings.t("action.mute")) }
    function power(): void { remoteClient.sendKey("sleep", strings.t("action.power")) }
    function ring(): void { remoteClient.ringRemotes() }
    function launchApp(packageId: string): void { remoteClient.launchApp(packageId, packageId) }
    function sendText(text: string): void { remoteClient.sendText(text) }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰻅"
    slotSize: root.vertical ? Style.bar.iconSlot : Style.bar.statusSlot
    active: remoteClient.voiceActive || remoteClient.pairingPromptOpen
    tooltipText: {
      const header = strings.t("plugin.title")
      const hints = strings.t("bar.hints")
      if (!remoteClient.hasDevice) {
        return strings.t("bar.tooltipNoDevice").arg(header).arg(hints)
      }
      const pairLabel = remoteClient.isPaired ? strings.t("bar.paired") : strings.t("bar.unpaired")
      if (remoteClient.voiceActive) {
        return strings.t("bar.tooltipDeviceListening")
          .arg(header)
          .arg(remoteClient.activeName)
          .arg(pairLabel)
          .arg(hints)
      }
      return strings.t("bar.tooltipDevice")
        .arg(header)
        .arg(remoteClient.activeName)
        .arg(pairLabel)
        .arg(hints)
    }

    onPressed: function(mouseButton) {
      if (mouseButton === Qt.MiddleButton) {
        remoteClient.sendKey("play_pause", strings.t("action.playPause"))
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
    anchors.left: (!root.vertical && root.fixedEdge === "end") ? button.left : undefined
    anchors.right: (!root.vertical && root.fixedEdge === "end") ? undefined : button.right
    anchors.bottomMargin: root.vertical ? Style.space(2) : Style.space(3)
    anchors.leftMargin: (!root.vertical && root.fixedEdge === "end") ? Style.space(3) : 0
    anchors.rightMargin: root.vertical ? Style.space(4) : Style.space(3)
    width: Style.space(6)
    height: Style.space(6)
    radius: width / 2
    color: remoteClient.voiceActive
      ? Commons.Color.urgent
      : (remoteClient.isPaired ? Commons.Color.accent : Qt.darker(root.barForeground, 1.5))
    z: 10
  }
}
