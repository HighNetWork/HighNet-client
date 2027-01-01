import { createCliRenderer } from '@opentui/core'
import { execFile } from 'node:child_process'
import { HighNetApi, type Config, type DeviceStatus, type GpuService, type Status } from './api'
import { adjustRange, canEnableGpuSharing, collectSessionLogs, isSessionConflict, moveSelection, routeTuiInput, SETUP_FIELDS, stopConfirmationActivation, type SetupField, type TuiInputAction, type TuiScreen } from './model'
import { waitForVmReady as waitForLaunchReady } from './launch'
import { detectSystemLanguage, languages, type LanguagePreference, type UiLanguage } from './i18n'
import { Dashboard } from './dashboard'
import { type ViewCard, type ViewLine, type ViewTone } from './view'
import { classifyLogLine } from './ui-components'
import { CLI_USAGE, formatVersion, parseCliArgs } from './cli'
import { TUI_VERSION } from './build-version'

type Screen = TuiScreen
type LogsReturnScreen = 'setup' | 'loading' | 'status' | 'launch-failed' | 'conflict' | 'confirm-stop' | 'gpu-details' | 'gpu-status-details'

const VM_START_TIMEOUT_MS = 300_000
const STARTUP_SPLASH_DURATION_MS = 5_000

export class HighNetTui {
  private renderer!: Awaited<ReturnType<typeof createCliRenderer>>
  private dashboard!: Dashboard
  private api: HighNetApi
  private config: Config | null = null
  private status: Status | null = null
  private deviceStatus: DeviceStatus | null = null
  private autostart = false
  private gpuSharing = false
  private gpuBackend: 'lupine' | 'llama' = 'lupine'
  private ram = 2048
  private cpu = 2
  private disk = 50
  private screen: Screen = 'setup'
  private selected = 0
  private logsReturnScreen: LogsReturnScreen = 'status'
  private gpuDetailsReturnScreen: 'setup' | 'status' = 'setup'
  private gpuPreflightTab: 'candidates' | 'details' = 'candidates'
  private gpuStatusTab: 'health' | 'diagnostics' = 'health'
  private message = ''
  private startupError = ''
  private started = false
  private launchInProgress = false
  private launchPhase: 'launch' | 'device' = 'launch'
  private launchStartedAt = 0
  private launchError = ''
  private disposed = false
  private saveTimer: ReturnType<typeof setTimeout> | undefined
  private pollTimer: ReturnType<typeof setInterval> | undefined
  private splashTimer: ReturnType<typeof setInterval> | undefined
  private bootStartedAt = 0
  private bootFrame = 0
  private bootPhase = 0
  private bootMessage = 'Checking VM status…'
  private languagePreference: LanguagePreference = 'auto'
  private language: UiLanguage = detectSystemLanguage()
  private readonly fields: readonly SetupField[] = SETUP_FIELDS
  private statusStopFocused = false
  private stopConfirmationSelection: 'confirm' | 'cancel' = 'confirm'

  constructor(apiUrl: string) {
    this.api = new HighNetApi(apiUrl)
    this.startupError = process.env.HIGHNET_TUI_STARTUP_ERROR || ''
  }

  async run() {
    this.renderer = await createCliRenderer({ targetFps: 30, exitOnCtrlC: false, useMouse: true })
    this.dashboard = new Dashboard(this.renderer, (controlId) => this.activateControl(controlId))
    this.renderer.keyInput.on('keypress', this.onKey)
    this.renderer.once('destroy', this.cleanup)

    this.bootStartedAt = Date.now()
    this.bootPhase = 0
    this.screen = 'boot'
    this.render()
    const readyFile = process.env.HIGHNET_TUI_READY_FILE
    if (readyFile) {
      try {
        const { writeFileSync } = await import('node:fs')
        writeFileSync(readyFile, 'ready', { flag: 'wx' })
      } catch (error) {
        console.error('Could not signal TUI renderer readiness:', error)
      }
    }
    this.splashTimer = setInterval(() => {
      this.bootFrame += 1
      this.render()
    }, 140)
    let targetScreen: Screen = 'setup'
    if (!this.startupError) {
      try {
        this.bootMessage = 'Connecting to the local HighNet API…'
        await this.api.initialize()
        this.bootPhase = 1
        this.bootMessage = 'Checking VM, host limits and GPU preflight…'
        await this.loadInitialState()
        this.bootPhase = 2
        targetScreen = this.status?.running ? 'status' : 'setup'
      } catch (error) {
        this.startupError = this.errorText(error)
        targetScreen = isSessionConflict(this.startupError) ? 'conflict' : 'error'
      }
    } else {
      targetScreen = isSessionConflict(this.startupError) ? 'conflict' : 'error'
    }
    this.bootMessage = 'Loading dashboard…'
    this.bootPhase = 3
    const remaining = Math.max(0, STARTUP_SPLASH_DURATION_MS - (Date.now() - this.bootStartedAt))
    if (remaining) await new Promise((resolve) => setTimeout(resolve, remaining))
    if (this.splashTimer) clearInterval(this.splashTimer)
    this.splashTimer = undefined
    this.screen = targetScreen
    this.render()
    if (!this.startupError) {
      this.pollTimer = setInterval(() => {
        if (this.screen !== 'loading') void this.refreshStatus()
      }, 2000)
    }
    if (process.env.HIGHNET_TUI_SMOKE_EXIT === '1') {
      await new Promise((resolve) => setTimeout(resolve, 300))
      this.cleanup()
      this.renderer.destroy()
      console.log('OPEN_TUI_RENDERER_OK')
    }
  }

  private loadInitialState = async () => {
    const [config, statusResult, autostartResult, languageResult] = await Promise.allSettled([
      this.api.config(), this.api.status(), this.api.autostart(), this.api.language(),
    ])
    if (config.status !== 'fulfilled') throw config.reason
    this.config = config.value
    this.ram = config.value.last.ram_mb
    this.cpu = config.value.last.cpu_cores
    this.disk = config.value.last.disk_gb
    this.gpuSharing = config.value.last.gpu_sharing ?? false
    this.gpuBackend = config.value.last.gpu_backend ?? 'lupine'
    if (statusResult.status === 'fulfilled') this.status = statusResult.value
    if (autostartResult.status === 'fulfilled') this.autostart = autostartResult.value.enabled
    if (languageResult.status === 'fulfilled') {
      const saved = languageResult.value.language
      if (saved === 'auto' || languages.some((item) => item.code === saved)) {
        this.languagePreference = saved as LanguagePreference
        this.language = saved === 'auto' || !saved ? detectSystemLanguage() : saved as UiLanguage
      }
    }
    if (this.status?.running) {
      await this.refreshDeviceStatus()
    }
  }

  private onKey = (key: { name: string; ctrl?: boolean; raw?: string; sequence?: string; code?: string; baseCode?: number }) => {
    const action = routeTuiInput(this.screen, key, { vmRunning: this.status?.running, started: this.started })
    if (action) this.performInputAction(action)
  }

  private performInputAction(action: TuiInputAction) {
    if (action === 'close') return this.quit()
    if (action === 'language') return void this.cycleLanguage()
    if (action === 'logs') {
      if (this.screen !== 'logs') {
        this.logsReturnScreen = this.screen === 'status' ? 'status'
          : this.screen === 'launch-failed' ? 'launch-failed'
            : this.screen === 'loading' ? 'loading'
              : this.screen === 'conflict' ? 'conflict'
                : this.screen === 'confirm-stop' ? 'confirm-stop'
                  : this.screen === 'gpu-details' || this.screen === 'gpu-status-details' ? this.screen : 'setup'
      }
      this.screen = 'logs'
    } else if (action === 'back') {
      if (this.screen === 'logs') this.screen = this.logsReturnScreen
      else if (this.screen === 'gpu-details' || this.screen === 'gpu-status-details') this.screen = this.gpuDetailsReturnScreen
      else if (this.screen === 'confirm-stop') this.screen = 'status'
      else if (this.screen === 'status') this.screen = 'setup'
      else if (this.screen === 'launch-failed') this.screen = 'setup'
    } else if (action === 'gpu-details') {
      this.gpuDetailsReturnScreen = this.screen === 'status' ? 'status' : 'setup'
      if (this.screen === 'status') {
        this.gpuStatusTab = 'health'
        this.screen = 'gpu-status-details'
      } else {
        this.gpuPreflightTab = 'candidates'
        this.screen = 'gpu-details'
      }
    } else if (action === 'open-device') this.openDeviceLink()
    else if (action === 'gpu-toggle') {
      if (this.screen === 'gpu-details') this.screen = 'setup'
      this.toggleGpu()
    } else if (action === 'autostart-toggle') void this.toggleAutostart()
    else if (action === 'status') this.screen = 'status'
    else if (action === 'loading') this.screen = 'loading'
    else if (action === 'stop-request') {
      this.screen = 'confirm-stop'
      this.stopConfirmationSelection = 'confirm'
    }
    else if (action === 'stop-select-prev' || action === 'stop-select-next') {
      this.stopConfirmationSelection = this.stopConfirmationSelection === 'confirm' ? 'cancel' : 'confirm'
    } else if (action === 'stop-activate') {
      if (stopConfirmationActivation(this.stopConfirmationSelection) === 'stop-confirm') return void this.stopVm()
      this.screen = 'status'
      this.message = 'Stop cancelled.'
    }
    else if (action === 'activate') return void this.activate()
    else if (action === 'stop-confirm') return void this.stopVm()
    else if (action === 'stop-cancel') {
      this.screen = 'status'
      this.message = 'Stop cancelled.'
    } else if (action === 'select-prev') this.selected = moveSelection(this.selected, -1, this.fields.length)
    else if (action === 'select-next') this.selected = moveSelection(this.selected, 1, this.fields.length)
    else if (action === 'adjust-prev') this.adjust(-1)
    else if (action === 'adjust-next') this.adjust(1)
    else if (action === 'scroll-up' || action === 'scroll-down') {
      if (this.screen === 'status') this.statusStopFocused = true
      this.dashboard.scrollBy(action === 'scroll-up' ? -1 : 1)
    } else if (action === 'scroll-page-up' || action === 'scroll-page-down') {
      this.dashboard.scrollBy(action === 'scroll-page-up' ? -10 : 10)
    } else if (action === 'scroll-home') this.dashboard.scrollTo(0)
    else if (action === 'scroll-end') this.dashboard.scrollTo(Number.POSITIVE_INFINITY)
    else if (action === 'tab-prev' || action === 'tab-next' || action === 'tab-one' || action === 'tab-two') {
      const tab = action === 'tab-one' ? 'first' : action === 'tab-two' ? 'second' : 'cycle'
      if (this.screen === 'gpu-details') {
        this.gpuPreflightTab = tab === 'first' ? 'candidates' : tab === 'second' ? 'details' : this.gpuPreflightTab === 'candidates' ? 'details' : 'candidates'
      } else if (this.screen === 'gpu-status-details') {
        this.gpuStatusTab = tab === 'first' ? 'health' : tab === 'second' ? 'diagnostics' : this.gpuStatusTab === 'health' ? 'diagnostics' : 'health'
      }
    }
    this.render()
  }

  private activateControl(controlId: string) {
    if (controlId.startsWith('tab:')) {
      const tabKey = controlId.slice(4)
      if (this.screen === 'gpu-details') this.gpuPreflightTab = tabKey === '1' ? 'candidates' : 'details'
      else if (this.screen === 'gpu-status-details') this.gpuStatusTab = tabKey === '1' ? 'health' : 'diagnostics'
      else return
      this.render()
      return
    }
    const index = this.fields.indexOf(controlId as SetupField)
    if (this.screen === 'setup' && index >= 0) this.selected = index
    if ((controlId === 'stop-vm' && this.screen === 'status' && this.status?.running) || (controlId === 'stop-confirm' && this.screen === 'confirm-stop')) {
      if (controlId === 'stop-confirm') {
        void this.stopVm()
        return
      }
      this.screen = 'confirm-stop'
      this.stopConfirmationSelection = 'confirm'
    } else if (controlId === 'stop-cancel' && this.screen === 'confirm-stop') {
      this.screen = 'status'
      this.message = 'Stop cancelled.'
    } else if (controlId === 'gpu' && this.screen === 'setup') {
      this.toggleGpu()
    } else if (controlId === 'autostart' && this.screen === 'setup') {
      void this.toggleAutostart()
    } else if (controlId === 'start' && this.screen === 'setup') {
      void this.startVm()
    } else if (controlId === 'status' && this.screen === 'setup') {
      this.screen = 'status'
    }
    this.render()
  }

  private adjust(direction: number) {
    const field = this.fields[this.selected]
    if (!this.config) return
    if (field === 'ram') {
      const { min, max } = this.config.limits.ram_mb
      this.ram = adjustRange(this.ram, direction, 256, min, max)
      this.saveProfileSoon()
    } else if (field === 'cpu') {
      const { min, max } = this.config.limits.cpu_cores
      this.cpu = adjustRange(this.cpu, direction, 1, min, max)
      this.saveProfileSoon()
    } else if (field === 'disk' && this.config.disk.resize_supported && !this.config.disk.over_budget) {
      const { min, max } = this.config.limits.disk_gb
      this.disk = adjustRange(this.disk, direction, 1, min, max)
      this.saveProfileSoon()
    }
  }

  private async activate() {
    const field = this.fields[this.selected]
    if (field === 'gpu') this.toggleGpu()
    else if (field === 'autostart') await this.toggleAutostart()
    else if (field === 'status') this.screen = 'status'
    else if (field === 'start') await this.startVm()
    else this.message = 'Use ←/→ to adjust the selected resource.'
    this.render()
  }

  private toggleGpu() {
    if (!this.config) return
    if (!canEnableGpuSharing(this.gpuSharing, this.config.gpu_compatibility?.can_start === true)) {
      this.message = this.gpuReason()
      return
    }
    this.gpuSharing = !this.gpuSharing
    this.message = ''
    this.saveProfileSoon()
  }

  private async toggleAutostart() {
    this.message = 'Updating autostart…'
    this.render()
    try {
      const result = await this.api.setAutostart(!this.autostart)
      if (result.ok === false) throw new Error(result.error || 'Could not update autostart.')
      this.autostart = result.enabled
      this.message = 'Autostart updated.'
    } catch (error) {
      this.message = this.errorText(error)
    }
    this.render()
  }

  private async cycleLanguage() {
    const choices: LanguagePreference[] = ['auto', ...languages.map((item) => item.code)]
    const current = choices.indexOf(this.languagePreference)
    this.languagePreference = choices[(current + 1 + choices.length) % choices.length] ?? 'auto'
    this.language = this.languagePreference === 'auto' ? detectSystemLanguage() : this.languagePreference
    this.render()
    if (this.screen === 'boot') return
    try {
      const result = await this.api.setLanguage(this.languagePreference)
      if (result.ok === false) throw new Error(result.error || 'Could not save language preference.')
    } catch (error) {
      this.message = `Language preference was not saved: ${this.errorText(error)}`
      this.render()
    }
  }

  private saveProfileSoon() {
    if (this.saveTimer) clearTimeout(this.saveTimer)
    this.saveTimer = setTimeout(() => {
      void this.api.saveProfile({
        ram_mb: this.ram,
        cpu_cores: this.cpu,
        disk_gb: this.disk,
        gpu_sharing: this.gpuSharing,
        gpu_backend: this.gpuBackend,
      }).then((result) => {
        if (result.ok === false) throw new Error(result.error || 'Profile save failed.')
        this.message = 'Settings saved.'
        this.render()
      })
        .catch((error) => { this.message = `Profile save failed: ${this.errorText(error)}`; this.render() })
    }, 350)
  }

  private async startVm() {
    if (!this.config) return
    if (this.gpuSharing && !this.config.gpu_compatibility?.can_start) {
      this.message = this.gpuReason()
      return
    }
    this.message = ''
    this.launchError = ''
    this.launchPhase = 'launch'
    this.launchStartedAt = Date.now()
    this.launchInProgress = true
    this.started = true
    this.screen = 'loading'
    this.render()
    try {
      const startResult = await this.api.start({
        ram_mb: this.ram,
        cpu_cores: this.cpu,
        disk_gb: this.disk,
        gpu_sharing: this.gpuSharing,
        gpu_backend: this.gpuBackend,
      })
      if (startResult.ok === false) throw new Error(startResult.error || 'VM start failed.')
      await this.waitForVmReady()
    } catch (error) {
      this.launchInProgress = false
      this.launchError = this.errorText(error)
      if (isSessionConflict(this.launchError)) {
        this.screen = 'conflict'
        this.started = false
      } else {
        this.screen = 'launch-failed'
      }
    }
    this.render()
  }

  private async waitForVmReady() {
    const outcome = await waitForLaunchReady(this.api, {
      timeoutMs: VM_START_TIMEOUT_MS,
      onStatus: (status) => { this.status = status; this.render() },
      onPhase: (phase) => { this.launchPhase = phase; this.render() },
      onError: (error) => { this.message = `Waiting for backend: ${this.errorText(error)}`; this.render() },
    })
    if (this.disposed) return
    this.launchInProgress = false
    if (outcome.kind === 'failed') {
      this.launchError = outcome.error
      this.started = false
      if (this.screen === 'logs') this.logsReturnScreen = 'launch-failed'
      else this.screen = 'launch-failed'
    } else if (outcome.kind === 'ready') {
      this.status = outcome.status
      this.deviceStatus = outcome.device
      this.message = 'VM is ready.'
      if (this.screen === 'logs') this.logsReturnScreen = 'status'
      else this.screen = 'status'
      void this.api.notifyVmReady('HighNet', 'VM is running and ready.').catch(() => {})
    } else {
      this.launchError = 'Timed out waiting for VM and the HighNet device service (300 seconds). The VM may still be running; check status before retrying.'
      this.message = this.launchError
      const target = this.status?.running ? 'status' : 'launch-failed'
      if (this.screen === 'logs') this.logsReturnScreen = target
      else this.screen = target
    }
    this.render()
  }

  private async stopVm() {
    this.message = 'Stopping VM…'
    this.render()
    try {
      const result = await this.api.stop()
      if (result.ok === false) throw new Error(result.error || 'VM stop failed.')
      this.screen = 'setup'
      this.status = null
      this.started = false
      this.launchInProgress = false
      this.message = 'VM stop requested.'
    } catch (error) {
      this.screen = 'status'
      this.message = `Stop failed: ${this.errorText(error)}`
    }
    this.render()
  }

  private async refreshStatus() {
    try {
      this.status = await this.api.status()
      if (this.status.running && this.started) {
        if (this.screen === 'logs' && this.logsReturnScreen === 'loading') this.logsReturnScreen = 'status'
      }
      if (this.status.running) await this.refreshDeviceStatus()
      else this.deviceStatus = null
      this.render()
    } catch (error) {
      this.message = `Status unavailable: ${this.errorText(error)}`
      this.render()
    }
  }

  private async refreshDeviceStatus() {
    try {
      this.deviceStatus = await this.api.deviceStatus()
    } catch {
      this.deviceStatus = { available: false, reason: 'unreachable' }
    }
  }

  private openDeviceLink() {
    const id = this.deviceStatus?.id
    if (!id) return
    const url = `https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=${encodeURIComponent(id)}`
    const command = process.platform === 'win32' ? 'rundll32.exe' : process.platform === 'darwin' ? 'open' : 'xdg-open'
    const args = process.platform === 'win32' ? ['url.dll,FileProtocolHandler', url] : [url]
    execFile(command, args, (error) => {
      if (error) {
        this.message = `Could not open Telegram link: ${this.errorText(error)}`
        this.render()
      }
    })
  }

  private gpuReason() {
    const backends = this.config?.gpu_compatibility?.backends ?? {}
    return Object.entries(backends).map(([name, backend]) => `${name}: ${backend.reason || 'no compatible GPU detected'}`).join('\n')
      || 'No compatible GPU backend detected.'
  }

  private render() {
    if (this.disposed || !this.dashboard) return
    if (this.screen === 'boot') {
      const spinner = ['◐', '◓', '◑', '◒'][this.bootFrame % 4]
      this.presentCards('HIGHNET', [{ title: 'HIGHNET · NODE CONSOLE', rows: [
        { text: 'HIGHNET  /  DECENTRALIZED COMPUTE', tone: 'title' },
        { text: 'TERMINAL NODE CONSOLE', tone: 'muted' },
        { text: `${spinner}  ${Math.floor((Date.now() - this.bootStartedAt) / 1000)}s · ${this.bootMessage}`, tone: 'normal' },
      ] }], 'Esc  Close TUI')
      return
    }
    if (this.screen === 'conflict') {
      this.presentCards('SESSION CONFLICT', [{ title: 'ANOTHER SESSION IS RUNNING', variant: 'alert', rows: [
        { text: this.launchError || this.startupError || 'The TUI will not attach to or replace another session.', tone: 'warning' },
        { text: 'No existing VM or GPU service was stopped.', tone: 'muted' },
      ] }], 'Esc Close TUI · another session is still running')
      return
    }
    if (this.screen === 'loading') {
      const elapsed = Math.max(0, Math.floor((Date.now() - this.launchStartedAt) / 1000))
      const spinner = ['◐', '◓', '◑', '◒'][Math.floor(Date.now() / 180) % 4]
      this.presentCards('START NODE', [{ title: 'STARTUP PIPELINE', rows: [
        { text: `${elapsed}s elapsed · ${Math.max(0, VM_START_TIMEOUT_MS / 1000 - elapsed)}s until timeout`, tone: 'muted' },
        ...(this.message ? [{ text: this.message, tone: 'warning' as const }] : []),
      ], steps: [
        {
          label: 'Virtual machine + GPU RPC',
          detail: this.launchPhase === 'launch' ? `${spinner} Starting QEMU and GPU services…` : 'VM is running; startup stage complete.',
          state: this.launchPhase === 'launch' ? 'active' : 'complete',
        },
        {
          label: 'HighNet device API',
          detail: this.launchPhase === 'device' ? `${spinner} Waiting for VM service on port 3004…` : 'Starts after the virtual machine is ready.',
          state: this.launchPhase === 'device' ? 'active' : 'pending',
        },
      ] }], 'Ctrl+L Launch logs  Ctrl+S Live status  Esc Close TUI (VM stays on)')
      return
    }
    if (this.screen === 'launch-failed') {
      this.presentCards('START NODE', [{ title: 'STARTUP FAILED', variant: 'alert', rows: [
        { text: this.launchError || 'VM startup failed.', tone: 'error' },
        { text: 'The VM was not stopped automatically.', tone: 'warning' },
      ] }], 'Ctrl+L Logs  Ctrl+S Check status  Ctrl+B Setup  Esc Close TUI')
      return
    }
    if (this.screen === 'error') {
      this.presentCards('STARTUP ERROR', [{ title: 'BACKEND UNAVAILABLE', variant: 'alert', rows: [{ text: this.startupError, tone: 'error' }] }], 'Esc Close TUI')
      return
    }
    if (this.screen === 'confirm-stop') {
      this.presentCards('STOP NODE', [{ title: 'CONFIRM STOP', variant: 'dialog', rows: [
        { text: 'Stop the virtual machine?', tone: 'warning' },
        { text: 'Active VM operations may be interrupted.', tone: 'normal' },
      ], controls: [
        { kind: 'action', controlId: 'stop-confirm', label: 'Confirm stop', selected: this.stopConfirmationSelection === 'confirm', tone: 'warning', hint: this.stopConfirmationSelection === 'confirm' ? 'Enter' : '← / →' },
        { kind: 'action', controlId: 'stop-cancel', label: 'Cancel', selected: this.stopConfirmationSelection === 'cancel', tone: 'action', hint: this.stopConfirmationSelection === 'cancel' ? 'Enter' : '← / →' },
      ] }], '←/→ Select  Enter Confirm selection  Ctrl+B Cancel  Esc Close TUI (VM stays on)')
      return
    }
    if (this.screen === 'status') {
      const services = Object.entries(this.status?.gpu_services ?? {}).flatMap(([name, service]) => {
        const devices = service.devices?.join(', ') || 'no device'
        const lines: ViewLine[] = [{
          text: `${name === 'lupine' ? 'LUPINE' : 'llama.cpp RPC'}  ${service.state || 'unknown'} · ${service.backend || 'GPU RPC'} · ${devices}`,
          tone: service.state === 'ready' ? 'success' : service.state === 'restarting' ? 'warning' : 'normal',
        }]
        for (const [alternative, details] of Object.entries(service.alternatives ?? {})) {
          lines.push({ text: `  ${alternative.toUpperCase()} ${details.state || 'unknown'}${details.reason ? ` · ${details.reason}` : ''}`, tone: 'muted' })
          for (const device of details.devices ?? []) {
            const name = typeof device === 'string' ? device : device.name || JSON.stringify(device)
            lines.push({ text: `    ${name}`, tone: 'muted' })
          }
          for (const excluded of details.excluded_devices ?? []) {
            lines.push({ text: `    EXCLUDED ${excluded.name} · ${excluded.reason}`, tone: 'warning' })
          }
          if (details.warning) lines.push({ text: `    ${details.warning}`, tone: 'warning' })
        }
        for (const excluded of service.excluded_devices ?? []) {
          lines.push({ text: `  EXCLUDED ${excluded.backend ? `${excluded.backend}: ` : ''}${excluded.name} · ${excluded.reason}`, tone: 'warning' })
        }
        if (service.error) lines.push({ text: `  ERROR ${service.error}`, tone: 'error' })
        if (service.restart_attempt) lines.push({ text: `  restart attempt ${service.restart_attempt}`, tone: 'warning' })
        if (service.client_address) lines.push({ text: `  client ${service.client_address}`, tone: 'muted' })
        return lines
      })
      const state = this.status?.running ? 'RUNNING' : this.status?.launch_done === false ? 'STARTING' : 'STOPPED'
      const device = this.deviceStatus
      const info = device?.deviceInfo
      const perf = device?.performance
      const formatPerf = (value: number | undefined) => value === undefined ? '—' : `${value}`
      const perfOne = `CPU ${formatPerf(perf?.cpuIndex)}   RAM ${formatPerf(perf?.ramIndex)}   GPU ${formatPerf(perf?.gpuIndex)}`
      const perfTwo = `Disk ${formatPerf(perf?.diskIndex)}   ↓ ${formatPerf(perf?.internetDownloadIndex)}   ↑ ${formatPerf(perf?.internetUploadIndex)}`
      const disk = info?.disk
      const memory = info?.ram
      const readWrite = disk && (disk.readSpeedMBps !== undefined || disk.writeSpeedMBps !== undefined)
        ? ` · I/O ↓${disk.readSpeedMBps ?? 0} ↑${disk.writeSpeedMBps ?? 0} MB/s`
        : ''
      const hostGpus = this.status?.gpu_host_devices?.map((gpu) =>
        `${gpu.name} · ${gpu.compute_cap ?? '—'} · driver ${gpu.driver_version ?? '—'} · ${gpu.memory_used_mib ?? 0}/${gpu.memory_total_mib ?? 0} MiB · ${gpu.utilization_percent ?? 0}%`,
      ).join(' | ')
      const stateRows: ViewLine[] = [
        { text: this.status?.mode_text || 'Mode —', tone: 'muted' },
      ]
      const gpuRows: ViewLine[] = [
        { text: services.length ? services.filter((line) => !line.text.trimStart().startsWith('EXCLUDED') && !line.text.trimStart().startsWith('ERROR')).slice(0, 3).map((line) => line.text.trim()).join('  ·  ') : 'No GPU backend active.', tone: 'normal' },
        ...(this.status?.gpu_transport?.includes('lupine') ? [{ text: this.status.gpu_client_connected ? 'LUPINE client connected' : 'Waiting for LUPINE client in VM', tone: this.status.gpu_client_connected ? 'success' as const : 'warning' as const }] : []),
        ...(this.status?.gpu_sharing ? [{ text: `RPC endpoint  ${this.status.gpu_rpc_address || '—'}`, tone: 'muted' as const }] : []),
        ...(hostGpus ? [{ text: hostGpus, tone: 'muted' as const }] : []),
      ]
      const deviceRows: ViewLine[] = device?.available && info ? [
        { text: `${device.name || 'HighNet device'}${info.hostname ? ` · ${info.hostname}` : ''} · ${info.platform || '—'} ${info.arch || ''}`, tone: 'normal' },
        ...(device.id ? [{ text: `ID ${device.id}  ·  Ctrl+O Open in Telegram`, tone: 'muted' as const }] : []),
      ] : [{
        text: device?.reason === 'unreachable' ? 'Service on VM port 3004 is unreachable.' : 'Waiting for the VM service on port 3004…',
        tone: device?.reason === 'unreachable' ? 'warning' : 'muted',
      }]
      const hardwareRows: ViewLine[] = info ? [
        { text: `CPU ${info.cpu?.freeCores ?? '—'} free / ${info.cpu?.cores ?? '—'} cores · RAM ${memory ? `${(memory.totalMB ?? 0) - (memory.freeMB ?? 0)}/${memory.totalMB ?? '—'} MB` : '—'}`, tone: 'muted' },
        { text: `Disk ${disk ? `${((disk.freeSpaceMB ?? 0) / 1024).toFixed(1)}/${((disk.totalSizeMB ?? 0) / 1024).toFixed(1)} GB` : '—'}${readWrite}`, tone: 'muted' },
      ] : []
      const sections: ViewCard[] = [
        { title: 'VM STATE', rows: stateRows, badges: [
          { label: state, tone: this.status?.running ? 'success' : 'warning' },
          ...(this.status?.pid ? [{ label: `PID ${this.status.pid}`, tone: 'muted' as const }] : []),
        ], controls: this.status?.running ? [
      { kind: 'action', label: 'Stop virtual machine', selected: this.statusStopFocused, tone: 'warning', controlId: 'stop-vm' },
        ] : [] },
        { title: 'GPU SHARING', rows: gpuRows, badges: [
          { label: this.status?.gpu_sharing ? 'GPU ON' : 'GPU OFF', tone: this.status?.gpu_sharing ? 'success' : 'muted' },
          ...(this.status?.gpu_backend ? [{ label: this.status.gpu_backend, tone: 'section' as const }] : []),
          ...(this.status?.gpu_sharing ? [{ label: this.status.gpu_server_ready ? 'RPC READY' : 'RPC STARTING', tone: this.status.gpu_server_ready ? 'success' as const : 'warning' as const }] : []),
        ] },
        { title: 'VM DEVICE', rows: deviceRows, badges: device?.available ? [
          { label: device.isLinked ? 'LINKED' : 'NOT LINKED', tone: device.isLinked ? 'success' : 'warning' },
          { label: device.apiConnection ? 'API ONLINE' : 'API OFFLINE', tone: device.apiConnection ? 'success' : 'error' },
        ] : [] },
        ...(device?.available && info ? [
          { title: 'PERFORMANCE INDEX', rows: [{ text: perfOne, tone: 'normal' as const }, { text: perfTwo, tone: 'normal' as const }] },
          { title: 'VM RESOURCES', rows: hardwareRows },
        ] : []),
        ...(device?.id ? [{
          title: 'DEVICE QR',
          rows: [{ text: 'Scan with Telegram to link this device.', tone: 'muted' as const }],
          qrValue: `https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=${encodeURIComponent(device.id)}`,
          qrLink: `Telegram link: https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=${encodeURIComponent(device.id)}`,
        }] : []),
        ...(this.message ? [{ title: 'NOTICE', rows: [{ text: this.message, tone: this.message.toLowerCase().includes('fail') ? 'error' as const : 'warning' as const }] }] : []),
      ]
      const stopHint = this.status?.running ? 'Enter / Ctrl+X Stop VM  ' : ''
      this.presentCards('VM STATUS', sections, `↑/↓ Select / Scroll  ${stopHint}Ctrl+B Setup  Ctrl+D GPU  Ctrl+L Logs  Esc Close TUI (VM stays on)`)
      return
    }

    if (this.screen === 'gpu-details') {
      const candidates = Object.entries(this.config?.gpu_compatibility?.backends ?? {})
      const tableRows = candidates.map(([name, backend]) => [
        name === 'lupine' ? 'LUPINE' : name.toUpperCase(),
        backend.state.toUpperCase(),
        backend.devices?.map((device) => typeof device === 'string' ? device : device.name || 'GPU').join(', ') || backend.reason || 'No compatible device',
      ])
      const showCandidates = this.gpuPreflightTab === 'candidates'
      this.presentCards('GPU PREFLIGHT', [{
        title: showCandidates ? 'BACKEND CANDIDATES' : 'COMPATIBILITY DETAILS',
        rows: showCandidates ? [] : this.gpuDetailsRows(),
        tabs: [
          { label: 'Candidates', key: '1', selected: showCandidates },
          { label: 'Details', key: '2', selected: !showCandidates },
        ],
        ...(showCandidates ? { table: {
          headers: ['BACKEND', 'STATE', 'DEVICE / RESULT'],
          rows: tableRows.length ? tableRows : [['GPU', 'UNKNOWN', 'Preflight data unavailable']],
          tones: tableRows.map((_, index) => candidates[index]?.[1].state === 'candidate' ? 'success' : 'warning'),
        } } : {}),
      }], '←/→ Switch tab  ↑/↓ Scroll  Ctrl+G Toggle sharing  Ctrl+B Back  Esc Close TUI')
      return
    }

    if (this.screen === 'gpu-status-details') {
      const services = Object.entries(this.status?.gpu_services ?? {})
      const showHealth = this.gpuStatusTab === 'health'
      this.presentCards('GPU STATUS', [{
        title: showHealth ? 'RPC SERVICE HEALTH' : 'DIAGNOSTICS / EXCLUDED DEVICES',
        rows: showHealth ? [] : this.gpuStatusDetailsRows(),
        tabs: [
          { label: 'Health', key: '1', selected: showHealth },
          { label: 'Diagnostics', key: '2', selected: !showHealth },
        ],
        ...(showHealth ? { table: {
          headers: ['SERVICE', 'STATE', 'BACKEND / DEVICE'],
          rows: services.length
            ? services.map(([name, service]) => [name === 'lupine' ? 'LUPINE' : name, (service.state || 'unknown').toUpperCase(), [service.backend, ...(service.devices ?? [])].filter(Boolean).join(' · ') || '—'])
            : [['GPU RPC', 'INACTIVE', 'No GPU backend is active']],
          tones: services.map(([, service]) => service.state === 'ready' ? 'success' : service.state === 'restarting' ? 'warning' : 'muted'),
        } } : {}),
      }], '←/→ Switch tab  ↑/↓ Scroll  Ctrl+B Back  Ctrl+L Logs  Esc Close TUI')
      return
    }

    if (this.screen === 'logs') {
      const logs = this.sessionLogs()
      const logCountLabel = logs.length === 1 ? '1 ENTRY' : `${logs.length} ENTRIES`
      this.presentCards('VM LOGS', [{ title: logCountLabel, rows: logs.length ? [] : [{ text: 'No VM log entries yet.', tone: 'muted' as const }], logs: logs.map(classifyLogLine) }], '↑/↓ Scroll  PgUp/PgDn Page  Home/End Jump  Ctrl+B Back  Esc Close TUI')
      return
    }

    const config = this.config
    const preflight = Object.entries(config?.gpu_compatibility?.backends ?? {})
    const diskInfo = config?.disk
    const diskWarning = diskInfo?.over_budget
      ? `VM disk ${diskInfo.cur_gb} GB · allocated ${diskInfo.allocated_gb} GB · host free ${diskInfo.free_gb_host} GB · safe max ${config?.limits.disk_gb.max} GB`
      : diskInfo && !diskInfo.resize_supported
        ? 'Disk resizing unavailable · qemu-img was not found.'
        : diskInfo?.cur_gb && diskInfo.cur_gb > (config?.limits.disk_gb.min ?? 10)
          ? 'Current image exceeds minimum size · shrinking is not supported.'
          : ''
    const preflightRows: ViewLine[] = preflight.length
      ? preflight.map(([name, backend]) => {
        const names = backend.devices?.map((item) => typeof item === 'string' ? item : `${item.name || ''}${item.warning ? ` (${item.warning})` : ''}`).filter(Boolean).join(', ')
        const selected = backend.selected_backend ? ` · ${backend.selected_backend}` : ''
        return {
          text: `${name === 'lupine' ? 'LUPINE' : 'llama.cpp'}${selected}  ${backend.state.toUpperCase()}${names ? ` · ${names}` : ''}`,
          tone: backend.state === 'candidate' ? 'success' : 'warning',
        }
      })
      : [{ text: 'No GPU backend detected.', tone: 'muted' }]
    const hostMemory = config?.host.avail_ram_mb
    const hostMemoryTotal = config?.host.total_ram_mb
    const hostMemoryText = hostMemory === undefined || hostMemoryTotal === undefined
      ? 'Host RAM unavailable'
      : `Host RAM  ${(hostMemory / 1024).toFixed(1)} / ${(hostMemoryTotal / 1024).toFixed(1)} GB free`
    const gpuDevices = [...new Set(preflight.flatMap(([, backend]) => backend.devices?.map((item) => typeof item === 'string' ? item : item.name || '').filter(Boolean) ?? []))]
    const sections: ViewCard[] = [
      {
        title: 'NODE OVERVIEW',
        badges: [{ label: 'API ONLINE', tone: 'success' }],
        rows: [
          { text: hostMemoryText, tone: 'normal' },
          { text: `Host CPU  ${config?.host.cpu_cores ?? '—'} logical cores`, tone: 'normal' },
          { text: `Host disk  ${config?.disk.free_gb_host ?? '—'} GB free`, tone: 'normal' },
          ...(this.message ? [{ text: this.message, tone: this.message.toLowerCase().includes('fail') ? 'error' as const : 'warning' as const }] : []),
        ],
      },
      {
        title: 'VM RESOURCE ALLOCATION',
        rows: diskWarning ? [{ text: diskWarning, tone: config?.disk.over_budget ? 'warning' as const : 'muted' as const }] : [],
        controls: [
          { kind: 'range', controlId: 'ram', label: 'Memory', value: this.ram, min: config?.limits.ram_mb.min ?? 0, max: config?.limits.ram_mb.max ?? this.ram, unit: 'MB', selected: this.fields[this.selected] === 'ram' },
          { kind: 'range', controlId: 'cpu', label: 'CPU cores', value: this.cpu, min: config?.limits.cpu_cores.min ?? 0, max: config?.limits.cpu_cores.max ?? this.cpu, unit: '', selected: this.fields[this.selected] === 'cpu' },
          { kind: 'range', controlId: 'disk', label: 'Virtual disk', value: this.disk, min: config?.limits.disk_gb.min ?? 0, max: config?.limits.disk_gb.max ?? this.disk, unit: 'GB', selected: this.fields[this.selected] === 'disk', disabled: !!config?.disk.over_budget || !config?.disk.resize_supported },
        ],
      },
      {
        title: 'GPU ACCELERATION',
        rows: [
          { text: gpuDevices.length ? gpuDevices.join(' · ') : 'No compatible GPU detected.', tone: gpuDevices.length ? 'normal' : 'muted' },
          ...preflightRows,
          { text: 'LUPINE for NVIDIA · llama.cpp RPC supports CUDA / Vulkan.', tone: 'muted' },
        ],
        controls: [
          { kind: 'toggle', controlId: 'gpu', label: `GPU sharing · ${this.gpuBackend === 'lupine' ? 'LUPINE' : 'llama.cpp RPC'}`, checked: this.gpuSharing, selected: this.fields[this.selected] === 'gpu', disabled: !this.gpuSharing && !config?.gpu_compatibility?.can_start, description: 'Uses compatible host GPU devices inside the VM.' },
        ],
      },
      {
        title: 'STARTUP OPTIONS',
        rows: [{ text: 'GPU and VM services start with the node.', tone: 'muted' }],
        controls: [
          { kind: 'toggle', controlId: 'autostart', label: 'Start VM when you sign in', checked: this.autostart, selected: this.fields[this.selected] === 'autostart' },
        ],
      },
      {
        title: 'ACTIONS',
        rows: [],
        controls: [
          { kind: 'action', controlId: 'start', label: 'Start virtual machine', selected: this.fields[this.selected] === 'start', tone: 'action' },
          { kind: 'action', controlId: 'status', label: 'View VM status', selected: this.fields[this.selected] === 'status', tone: 'action' },
        ],
      },
    ]
    this.presentCards(
      'NODE SETUP',
      sections,
      '↑/↓ Select  ←/→ Change  Enter Activate  Ctrl+G GPU  Ctrl+A Autostart  Ctrl+D Details  Ctrl+L Logs  Esc Close TUI',
      this.setupSelectionCard(),
    )
  }

  private setupSelectionCard() {
    const field = this.fields[this.selected]
    if (field === 'ram' || field === 'cpu' || field === 'disk') return 'VM RESOURCE ALLOCATION'
    if (field === 'gpu') return 'GPU ACCELERATION'
    if (field === 'autostart') return 'STARTUP OPTIONS'
    return 'ACTIONS'
  }

  private gpuDetailsRows(): ViewLine[] {
    const compatibility = this.config?.gpu_compatibility
    const rows: ViewLine[] = [
      { text: `GPU sharing ${this.gpuSharing ? 'ON' : 'OFF'} · selected RPC backend ${this.gpuBackend === 'lupine' ? 'LUPINE' : 'llama.cpp'}`, tone: this.gpuSharing ? 'success' : 'normal' },
      { text: 'Preflight candidates are not active until VM launch and service readiness.', tone: 'muted' },
      { text: 'NVIDIA can use CUDA; compatible GPUs can use Vulkan through llama.cpp RPC.', tone: 'muted' },
    ]
    for (const [name, backend] of Object.entries(compatibility?.backends ?? {})) {
      rows.push({
        text: `${name === 'lupine' ? 'LUPINE' : 'llama.cpp'} · ${backend.state.toUpperCase()}${backend.selected_backend ? ` · selected ${backend.selected_backend}` : ''}`,
        tone: backend.state === 'candidate' ? 'success' : 'warning',
      })
      for (const item of backend.devices ?? []) {
        const detail = typeof item === 'string' ? item : `${item.name || 'GPU'}${item.warning ? ` · ${item.warning}` : ''}`
        rows.push({ text: `  DEVICE  ${detail}`, tone: 'normal' })
      }
      for (const excluded of backend.excluded_devices ?? []) {
        rows.push({ text: `  EXCLUDED  ${excluded.name} · ${excluded.reason}`, tone: 'warning' })
      }
      if (backend.reason) rows.push({ text: `  REASON  ${backend.reason}`, tone: 'error' })
      for (const [subName, sub] of Object.entries(backend.backends ?? {})) {
        rows.push({ text: `  ${subName.toUpperCase()} · ${sub.state || 'unknown'}${sub.reason ? ` · ${sub.reason}` : ''}`, tone: sub.state === 'candidate' ? 'success' : 'warning' })
        for (const item of sub.devices ?? []) {
          const detail = typeof item === 'string' ? item : JSON.stringify(item)
          rows.push({ text: `    ${detail}`, tone: 'muted' })
        }
        for (const excluded of sub.excluded_devices ?? []) {
          rows.push({ text: `    EXCLUDED  ${excluded.name} · ${excluded.reason}`, tone: 'warning' })
        }
        if (sub.warning) rows.push({ text: `    ${sub.warning}`, tone: 'warning' })
      }
    }
    if (!compatibility) rows.push({ text: 'GPU preflight is unavailable.', tone: 'warning' })
    if (compatibility && !compatibility.can_start) rows.push({ text: 'GPU sharing cannot be enabled until at least one backend is compatible.', tone: 'error' })
    rows.push({ text: '↑/↓ Scroll  PgUp/PgDn Page  Ctrl+G Toggle sharing  Ctrl+B Back', tone: 'action' })
    return rows.slice(0, -1)
  }

  private gpuStatusDetailsRows(): ViewLine[] {
    const rows: ViewLine[] = []
    for (const [name, service] of Object.entries(this.status?.gpu_services ?? {})) {
      rows.push({
        text: `${name === 'lupine' ? 'LUPINE' : 'llama.cpp RPC'} · ${service.state || 'unknown'} · ${service.backend || 'GPU RPC'}`,
        tone: service.state === 'ready' ? 'success' : service.state === 'restarting' ? 'warning' : 'normal',
      })
      for (const device of service.devices ?? []) rows.push({ text: `  DEVICE  ${device}`, tone: 'normal' })
      for (const excluded of service.excluded_devices ?? []) rows.push({ text: `  EXCLUDED  ${excluded.backend ? `${excluded.backend}: ` : ''}${excluded.name} · ${excluded.reason}`, tone: 'warning' })
      for (const [alternative, details] of Object.entries(service.alternatives ?? {})) {
        rows.push({ text: `  ${alternative.toUpperCase()} · ${details.state || 'unknown'}${details.reason ? ` · ${details.reason}` : ''}`, tone: 'muted' })
        for (const device of details.devices ?? []) {
          rows.push({ text: `    ${typeof device === 'string' ? device : JSON.stringify(device)}`, tone: 'muted' })
        }
        for (const excluded of details.excluded_devices ?? []) rows.push({ text: `    EXCLUDED  ${excluded.name} · ${excluded.reason}`, tone: 'warning' })
        if (details.warning) rows.push({ text: `    ${details.warning}`, tone: 'warning' })
      }
      for (const diagnostic of service.diagnostics ?? []) rows.push({ text: `  ${diagnostic}`, tone: 'warning' })
      if (service.error) rows.push({ text: `  ERROR  ${service.error}`, tone: 'error' })
      if (service.restart_attempt) rows.push({ text: `  restart attempt ${service.restart_attempt}`, tone: 'warning' })
      if (service.client_address) rows.push({ text: `  client ${service.client_address}`, tone: 'muted' })
    }
    if (!rows.length) rows.push({ text: 'No GPU backend is active.', tone: 'muted' })
    for (const gpu of this.status?.gpu_host_devices ?? []) {
      rows.push({ text: `HOST GPU  ${gpu.name} · ${gpu.compute_cap ?? '—'} · driver ${gpu.driver_version ?? '—'} · ${gpu.memory_used_mib ?? 0}/${gpu.memory_total_mib ?? 0} MiB · ${gpu.utilization_percent ?? 0}%`, tone: 'muted' })
    }
    return rows
  }

  private presentCards(title: string, cards: ViewCard[], footer: string, revealCard?: string) {
    const currentLanguage = languages.find((item) => item.code === this.language)
    this.dashboard.update({
      title: `${title}   ${currentLanguage?.flag ?? ''} ${currentLanguage?.name ?? this.language} (Ctrl+V)`,
      cards,
      footer: `${footer}   Ctrl+V Language`,
      language: this.language,
      width: this.renderer.width,
      revealCard,
    })
  }

  private sessionLogs() {
    return collectSessionLogs(this.status)
  }

  private errorText(error: unknown) {
    return error instanceof Error ? error.message : String(error)
  }

  private cleanup = () => {
    this.disposed = true
    if (this.pollTimer) clearInterval(this.pollTimer)
    if (this.splashTimer) clearInterval(this.splashTimer)
    if (this.saveTimer) clearTimeout(this.saveTimer)
  }

  private quit() {
    this.cleanup()
    this.renderer.destroy()
    process.exit(0)
  }
}

const apiUrl = process.env.HIGHNET_API_URL || 'http://127.0.0.1:8765'
if (import.meta.main) {
  const request = parseCliArgs(process.argv.slice(2))
  if (request.kind === 'help') console.log(CLI_USAGE)
  else if (request.kind === 'version') console.log(formatVersion(TUI_VERSION))
  else if (request.kind === 'error') {
    console.error(request.message)
    console.error('Use --help to see available options.')
    process.exitCode = 2
  } else {
    await new HighNetTui(apiUrl).run()
  }
}
