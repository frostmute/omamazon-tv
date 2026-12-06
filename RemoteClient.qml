pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io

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
  property bool voiceActive: false
  property string statusMessage: ""
  property string errorMessage: ""
  property string lastCommandLabel: ""

  property var commandQueue: []

  readonly property bool hasDevice: activeDevice !== null
  readonly property bool isPaired: activeDevice ? activeDevice.paired === true : false
  readonly property bool restTrusted: activeDevice ? activeDevice.restTrusted === true : false
  readonly property bool voiceTrusted: activeDevice ? activeDevice.voiceTrusted === true : false
  readonly property string activeName: activeDevice ? sanitizeMarkup(activeDevice.name || activeDevice.host) : ""
  readonly property string activeModel: activeDevice ? sanitizeMarkup(activeDevice.modelLabel || activeDevice.model || "Fire TV") : ""

  // Neutralize markup characters before passing untrusted network strings into
  // shared Omarchy components (such as tooltips or notification sinks).
  function sanitizeMarkup(value) {
    if (value === null || value === undefined) return ""
    return String(value)
      .replace(/[\u0000-\u001f\u007f]/g, " ")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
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
    _enqueue(["discover"], "Scan LAN", function(ok, data) {
      root.discovering = false
      if (ok && data) {
        _applyStatusPayload(data)
        var n = Number(data.discoveredCount || 0)
        root.statusMessage = n > 0 ? ("Found " + n + " device" + (n === 1 ? "" : "s")) : "No new devices found"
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
    _enqueue(args, "Add device", function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.statusMessage = "Added " + root.activeName
      }
    })
  }

  function selectDevice(deviceId) {
    if (!deviceId) return
    _enqueue(["select-device", "--id", String(deviceId)], "Switch device", function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.apps = []
      }
    })
  }

  function removeDevice(deviceId) {
    if (!deviceId) return
    _enqueue(["remove-device", "--id", String(deviceId)], "Remove device", function(ok, data) {
      if (ok && data) _applyStatusPayload(data)
    })
  }

  function wakeDevice() {
    _enqueue(["wake"], "Wake", function(ok, data) {
      if (ok && data) {
        root.statusMessage = data.woken ? "Remote service awake" : "Wake signal sent"
      }
    })
  }

  function startPairing() {
    errorMessage = ""
    _enqueue(["pair-start"], "Request PIN", function(ok) {
      if (ok) {
        root.pairingPromptOpen = true
        root.statusMessage = "Check your TV for the 4-digit PIN"
      }
    })
  }

  function verifyPin(pin) {
    var cleanPin = String(pin || "").trim()
    if (!cleanPin) return
    _enqueue(["pair-verify", "--stdin"], "Verify PIN", function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.statusMessage = "Paired with " + root.activeName
        fetchApps()
      }
    }, cleanPin)
  }

  function unpairDevice() {
    _enqueue(["unpair"], "Unpair", function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.pairingPromptOpen = false
        root.statusMessage = "Unpaired"
      }
    })
  }

  function sendKey(actionName, label) {
    if (!actionName) return
    _enqueue(["key", String(actionName)], label || actionName, function(ok) {
      if (ok) root.statusMessage = (label || actionName) + " sent"
    })
  }

  function sendText(text, callback) {
    var val = String(text || "")
    if (!val) return
    _enqueue(["text", "--stdin"], "Send text", function(ok) {
      if (ok) root.statusMessage = "Text sent to TV"
      if (callback) callback(ok)
    }, val)
  }

  function fetchApps() {
    if (loadingApps) return
    loadingApps = true
    _enqueue(["apps"], "Load apps", function(ok, data) {
      root.loadingApps = false
      if (ok && data && Array.isArray(data.apps)) {
        root.apps = data.apps
      }
    })
  }

  function launchApp(packageId, label) {
    if (!packageId) return
    _enqueue(["launch", String(packageId)], label || packageId, function(ok) {
      if (ok) root.statusMessage = "Launched " + (label || packageId)
    })
  }

  function ringRemotes() {
    _enqueue(["ring"], "Find Remote", function(ok) {
      if (ok) root.statusMessage = "Ringing physical Fire TV remote"
    })
  }

  function saveBinding(slot, label, kind, value) {
    _enqueue([
      "set-binding",
      "--slot", String(slot),
      "--label", String(label),
      "--kind", String(kind),
      "--value", String(value)
    ], "Save shortcut", function(ok, data) {
      if (ok && data) {
        _applyStatusPayload(data)
        root.statusMessage = "Saved shortcut " + sanitizeMarkup(label)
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
    statusMessage = "Listening for Alexa command…"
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
          var ev = JSON.parse(line)
          if (ev.ok === false && ev.message) {
            root.errorMessage = ev.error === "identity_untrusted"
              ? "Device trust required. Open Devices → Trust setup."
              : String(ev.message)
            root.statusMessage = ""
            root.voiceActive = false
          } else if (ev.state === "listening") {
            root.voiceActive = true
            root.statusMessage = "Alexa listening… Speak now"
          } else if (ev.state === "cancelled") {
            root.voiceActive = false
            root.statusMessage = "Alexa command cancelled"
          } else if (ev.state === "stopped") {
            root.voiceActive = false
            root.statusMessage = "Alexa command sent"
          }
        } catch (e) {}
      }
    }
    onExited: function(exitCode) {
      voiceStopTimer.stop()
      root.voiceActive = false
      if (exitCode !== 0) {
        root.statusMessage = ""
        if (!root.errorMessage) root.errorMessage = "Voice command failed"
      }
    }
  }

  function _enqueue(args, label, callback, input) {
    if (commandQueue.length >= 24) {
      root.errorMessage = "Command queue is full. Try again."
      if (callback) callback(false, {ok: false, error: "queue_full", message: root.errorMessage})
      return
    }
    commandQueue.push({ args: args, label: label, callback: callback || null, input: input })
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
        root.errorMessage = (parsed && parsed.error === "identity_untrusted")
          ? "Device trust required. Open Devices → Trust setup."
          : ((parsed && parsed.message) ? String(parsed.message) : ("Command failed (" + exitCode + ")"))
      } else {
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
