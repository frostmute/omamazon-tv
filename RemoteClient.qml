pragma ComponentBehavior: Bound

import QtQuick
import Quickshell.Io
import qs.Commons as Commons

Item {
  id: root

  readonly property string backendBin: decodeURIComponent(String(Qt.resolvedUrl("bin/omamazon-tv")).replace(/^file:\/\//, ""))

  property var activeDevice: null
  property string activeDeviceId: ""
  property var devices: []
  property var presets: []
  property var proButtons: []
  property var apps: []

  property bool busy: false
  property bool discovering: false
  property bool loadingApps: false
  property bool pairingPromptOpen: false
  property bool trustPromptOpen: false
  property bool trustPairAfter: false
  property string pendingRestFingerprint: ""
  property string pendingVoiceFingerprint: ""
  property bool voiceActive: false
  property bool volumeSupported: true
  property string statusMessage: ""
  property string errorMessage: ""
  property string lastCommandLabel: ""

  property var commandQueue: []

  signal statusMutated()

  readonly property bool hasDevice: activeDevice !== null
  readonly property bool isPaired: activeDevice ? activeDevice.paired === true : false
  readonly property bool restTrusted: activeDevice ? activeDevice.restTrusted === true : false
  readonly property bool voiceTrusted: activeDevice ? activeDevice.voiceTrusted === true : false
  readonly property bool adbEnabled: activeDevice ? activeDevice.adbEnabled === true : false
  readonly property string adbSerial: activeDevice ? sanitizeMarkup(activeDevice.adbSerial || "") : ""
  readonly property string activeName: activeDevice ? sanitizeMarkup(activeDevice.name || activeDevice.host) : ""
  readonly property string activeModel: activeDevice ? sanitizeMarkup(activeDevice.modelLabel || activeDevice.model || "Fire TV") : ""

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  // Neutralize control chars and angle brackets before passing untrusted network
  // strings into any shared Omarchy component (such as bar tooltips).
  function sanitizeMarkup(value) {
    if (value === null || value === undefined) return ""
    return String(value)
      .replace(/[\u0000-\u001f\u007f]/g, " ")
      .replace(/[<>]/g, "")
      .trim()
  }

  function _applyStatusPayload(data) {
    if (!data) return
    if ("activeDeviceId" in data) root.activeDeviceId = String(data.activeDeviceId || "")
    if ("activeDevice" in data) root.activeDevice = data.activeDevice || null
    if ("devices" in data && Array.isArray(data.devices)) root.devices = data.devices
    if ("presets" in data && Array.isArray(data.presets)) root.presets = data.presets
    if ("proButtons" in data && Array.isArray(data.proButtons)) root.proButtons = data.proButtons
  }

  function refreshStatus() {
    _enqueue(["status"], "", function(ok, data) {
      if (ok && data) _applyStatusPayload(data)
    })
  }

  function discoverDevices() {
    if (discovering) return
    discovering = true
    errorMessage = ""
    _enqueue(["discover"], strings.t("action.scan"), function(ok, data) {
      root.discovering = false
      if (ok && data) {
        _applyStatusPayload(data)
        const n = Number(data.discoveredCount || 0)
        root.statusMessage = n > 0
          ? strings.tn("status.discoveredDevices", n).arg(Commons.I18n.formatNumber(n))
          : strings.t("status.noDevicesFound")
        root.statusMutated()
      }
    })
  }

  function addDevice(host, name) {
    var trimmedHost = String(host || "").trim()
    if (!trimmedHost) return
    var args = ["add-device", "--host", trimmedHost]
    var trimmedName = String(name || "").trim()
    if (trimmedName) {
      args.push("--name")
      args.push(trimmedName)
    }
    _enqueue(args, strings.t("action.add"), function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.statusMessage = strings.t("status.addedDevice").arg(root.activeName)
        root.statusMutated()
      }
    })
  }

  function formatFingerprint(fp) {
    var clean = sanitizeMarkup(fp).toUpperCase().replace(/[^0-9A-F]/g, "")
    if (!clean) return ""
    const pairs = []
    for (let i = 0; i < clean.length; i += 2) {
      pairs.push(clean.slice(i, i + 2))
    }
    return pairs.join(":")
  }

  function selectDevice(deviceId) {
    if (!deviceId) return
    _enqueue(["select-device", "--id", String(deviceId)], strings.t("action.use"), function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.trustPromptOpen = false
        root.pendingRestFingerprint = ""
        root.pendingVoiceFingerprint = ""
        root.apps = []
        root.volumeSupported = true
        root.statusMutated()
      }
    })
  }

  function removeDevice(deviceId) {
    if (!deviceId) return
    _enqueue(["remove-device", "--id", String(deviceId)], strings.t("action.remove"), function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.trustPromptOpen = false
        root.pendingRestFingerprint = ""
        root.pendingVoiceFingerprint = ""
        root.volumeSupported = true
        root.statusMutated()
      }
    })
  }

  function fetchDeviceInfo() {
    if (!hasDevice || !isPaired) return
    _enqueue(["device-info"], "", function(ok, data) {
      if (ok && data && data.info && ("isVolumeControlsSupported" in data.info)) {
        root.volumeSupported = data.info.isVolumeControlsSupported !== false
      }
    }, undefined, true)
  }

  function wakeDevice() {
    _enqueue(["wake"], strings.t("action.wake"), function(ok, data) {
      if (ok && data) {
        root.statusMessage = data.woken ? strings.t("status.woken") : strings.t("status.wakeSent")
      }
    })
  }

  function requestTrustReview(pairAfter) {
    if (!hasDevice) return
    errorMessage = ""
    _enqueue(["fingerprint"], strings.t("action.trust"), function(ok, data) {
      if (ok && data && data.sha256) {
        root.pendingRestFingerprint = sanitizeMarkup(data.sha256)
        root.pendingVoiceFingerprint = sanitizeMarkup(data.voiceSha256 || "")
        root.trustPairAfter = pairAfter === true
        root.pairingPromptOpen = false
        root.trustPromptOpen = true
        root.statusMessage = strings.t("status.confirmFingerprint")
      }
    })
  }

  function cancelTrustPrompt() {
    trustPromptOpen = false
    trustPairAfter = false
    pendingRestFingerprint = ""
    pendingVoiceFingerprint = ""
  }

  function confirmPendingTrust() {
    var restFp = root.pendingRestFingerprint
    var voiceFp = root.pendingVoiceFingerprint
    var shouldPair = root.trustPairAfter
    if (!restFp) return

    var finishTrust = function() {
      root.cancelTrustPrompt()
      root.statusMutated()
      if (shouldPair) {
        root.startPairing()
      } else {
        root.statusMessage = strings.t("status.trustedDevice").arg(root.activeName)
        root.fetchDeviceInfo()
        if (root.isPaired) root.fetchApps()
      }
    }

    var maybeTrustVoice = function() {
      if (voiceFp && !root.voiceTrusted) {
        _enqueue(["trust-device", "--voice", "--sha256", voiceFp], strings.t("action.confirmTrust"), function(ok, data) {
          if (ok && data) _applyStatusPayload(data)
          if (ok) finishTrust()
        })
      } else {
        finishTrust()
      }
    }

    if (!root.restTrusted) {
      _enqueue(["trust-device", "--sha256", restFp], strings.t("action.confirmTrust"), function(ok, data) {
        if (ok && data) _applyStatusPayload(data)
        if (ok) maybeTrustVoice()
      })
    } else {
      maybeTrustVoice()
    }
  }

  function setAdbFallback(enabled) {
    if (!hasDevice) return
    errorMessage = ""
    const flag = enabled ? "--enable" : "--disable"
    const label = enabled ? strings.t("action.enableAdb") : strings.t("action.disableAdb")
    _enqueue(["set-adb", flag], label, function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.statusMessage = enabled
          ? strings.t("status.adbEnabled").arg(root.activeName)
          : strings.t("status.adbDisabled").arg(root.activeName)
        root.statusMutated()
      }
    })
  }

  function startPairing() {
    errorMessage = ""
    if (hasDevice && !restTrusted) {
      requestTrustReview(true)
      return
    }
    _enqueue(["pair-start"], strings.t("action.pair"), function(ok) {
      if (ok) {
        root.trustPromptOpen = false
        root.pairingPromptOpen = true
        root.statusMessage = strings.t("status.checkPin")
      }
    })
  }

  function verifyPin(pin) {
    var cleanPin = String(pin || "").trim()
    if (!cleanPin) return
    _enqueue(["pair-verify", "--stdin"], strings.t("action.verify"), function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.statusMessage = strings.t("status.pairedWith").arg(root.activeName)
        root.statusMutated()
        fetchApps()
      }
    }, cleanPin)
  }

  function unpairDevice() {
    _enqueue(["unpair"], strings.t("action.unpair"), function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.volumeSupported = true
        root.statusMessage = strings.t("status.unpairedDone")
        root.statusMutated()
      }
    })
  }

  function sendKey(actionName, label) {
    if (!actionName) return
    var display = sanitizeMarkup(label || actionName)
    _enqueue(["key", String(actionName)], display, function(ok) {
      if (ok) root.statusMessage = strings.t("status.sentAction").arg(display)
    })
  }

  function sendText(text, callback) {
    var val = String(text || "")
    if (!val) return
    _enqueue(["text", "--stdin"], strings.t("action.send"), function(ok) {
      if (ok) root.statusMessage = strings.t("status.textSent")
      if (callback) callback(ok)
    }, val)
  }

  function fetchApps() {
    if (loadingApps) return
    loadingApps = true
    _enqueue(["apps"], strings.t("action.refreshApps"), function(ok, data) {
      root.loadingApps = false
      if (ok && data && Array.isArray(data.apps)) {
        root.apps = data.apps
        if (data.source === "device") {
          let installedCount = 0
          for (let i = 0; i < data.apps.length; i++) {
            if (data.apps[i] && data.apps[i].installed) installedCount++
          }
          if (installedCount > 0) {
            root.statusMessage = strings.tn("status.loadedApps", installedCount)
              .arg(Commons.I18n.formatNumber(installedCount))
          }
        } else if (root.isPaired) {
          root.statusMessage = strings.t("status.curatedApps")
        }
      }
    })
  }

  function launchApp(packageId, label) {
    if (!packageId) return
    var display = sanitizeMarkup(label || packageId)
    _enqueue(["launch", String(packageId)], display, function(ok) {
      if (ok) root.statusMessage = strings.t("status.launchedApp").arg(display)
    })
  }

  function ringRemotes() {
    _enqueue(["ring"], strings.t("action.ring"), function(ok) {
      if (ok) root.statusMessage = strings.t("status.ringing")
    })
  }

  function saveBinding(slot, label, kind, value) {
    var display = sanitizeMarkup(label)
    _enqueue([
      "set-binding",
      "--slot", String(slot),
      "--label", String(label),
      "--kind", String(kind),
      "--value", String(value)
    ], display, function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.statusMessage = strings.t("status.savedShortcut").arg(display)
        root.statusMutated()
      }
    })
  }

  function toggleVoice() {
    if (voiceActive) {
      stopVoice()
    } else {
      startVoice()
    }
  }

  function startVoice() {
    if (voiceActive || !hasDevice || !isPaired) return
    errorMessage = ""
    statusMessage = strings.t("status.voiceStarting")
    voiceProc.command = [root.backendBin, "voice-stream"]
    voiceProc.running = true
    voiceActive = true
  }

  function stopVoice() {
    if (!voiceProc.running) {
      voiceActive = false
      return
    }
    voiceProc.write("stop\n")
    voiceStopTimer.restart()
  }

  Timer {
    id: voiceStopTimer
    interval: 1200
    onTriggered: {
      if (voiceProc.running) voiceProc.signal(15)
    }
  }

  Process {
    id: voiceProc
    stdinEnabled: true
    stdout: SplitParser {
      onRead: function(line) {
        try {
          const ev = JSON.parse(line)
          if (ev.ok === false && ev.message) {
            root.errorMessage = ev.error === "identity_untrusted"
              ? strings.t("status.trustRequired")
              : root.sanitizeMarkup(ev.message)
            root.statusMessage = ""
            root.voiceActive = false
          } else if (ev.state === "listening") {
            root.voiceActive = true
            root.statusMessage = strings.t("status.voiceListening")
          } else if (ev.state === "cancelled") {
            root.voiceActive = false
            root.statusMessage = strings.t("status.voiceCancelled")
          } else if (ev.state === "stopped") {
            root.voiceActive = false
            root.statusMessage = strings.t("status.voiceSent")
          }
        } catch (e) {}
      }
    }
    onExited: function(exitCode) {
      voiceStopTimer.stop()
      root.voiceActive = false
      if (exitCode !== 0) {
        root.statusMessage = ""
        if (!root.errorMessage) root.errorMessage = strings.t("status.voiceFailed")
      }
    }
  }

  function _enqueue(args, label, callback, input, silent) {
    if (commandQueue.length >= 24) {
      root.errorMessage = strings.t("status.queueFull")
      if (callback) callback(false, {ok: false, error: "queue_full", message: root.errorMessage})
      return
    }
    commandQueue.push({ args: args, label: label, callback: callback || null, input: input, silent: silent === true })
    _drainQueue()
  }

  property var _activeJob: null

  function _drainQueue() {
    if (cmdProc.running || commandQueue.length === 0) return
    _activeJob = commandQueue.shift()
    root.busy = true
    if (_activeJob.label) root.lastCommandLabel = _activeJob.label
    cmdProc.command = [root.backendBin].concat(_activeJob.args)
    cmdProc.running = true
  }

  Process {
    id: cmdProc
    stdinEnabled: true
    onStarted: {
      if (root._activeJob && root._activeJob.input !== undefined)
        cmdProc.write(JSON.stringify(root._activeJob.input) + "\n")
    }
    stdout: StdioCollector {
      id: cmdOut
      waitForEnd: true
    }
    onExited: function(exitCode) {
      root.busy = false
      var job = root._activeJob
      root._activeJob = null
      var parsed = null
      if (cmdOut.text) {
        try {
          parsed = JSON.parse(cmdOut.text.trim().split("\n").pop())
        } catch (e) {}
      }
      var ok = exitCode === 0 && (!parsed || parsed.ok !== false)
      if (!ok) {
        if (parsed && parsed.error === "not_paired") {
          root.pairingPromptOpen = false
        }
        if (parsed && parsed.error === "volume_unsupported") {
          root.volumeSupported = false
        }
        if (!job || !job.silent) {
          root.errorMessage = (parsed && parsed.error === "identity_untrusted")
            ? strings.t("status.trustRequired")
            : ((parsed && parsed.message)
              ? root.sanitizeMarkup(parsed.message)
              : strings.t("status.commandFailed").arg(Commons.I18n.formatNumber(exitCode)))
        }
      } else if (!job || !job.silent) {
        root.errorMessage = ""
      }
      if (job && job.callback) job.callback(ok, parsed)
      Qt.callLater(root._drainQueue)
    }
  }

  Component.onCompleted: {
    refreshStatus()
  }
}
