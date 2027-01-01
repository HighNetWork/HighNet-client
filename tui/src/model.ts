export type SetupField = 'ram' | 'cpu' | 'disk' | 'gpu' | 'autostart' | 'start' | 'status'

export const SETUP_FIELDS: readonly SetupField[] = ['ram', 'cpu', 'disk', 'gpu', 'autostart', 'start', 'status']

export function moveSelection(current: number, direction: -1 | 1, count: number): number {
  if (count < 1) return 0
  return (current + direction + count) % count
}

export function adjustRange(value: number, direction: -1 | 1, step: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value + direction * step))
}

export function canEnableGpuSharing(enabled: boolean, hasCandidate: boolean): boolean {
  return !enabled || hasCandidate
}

export function mustConfirmExit(vmRunning: boolean, launchInProgress: boolean): boolean {
  return vmRunning || launchInProgress
}

export type ShortcutKey = {
  name: string
  ctrl?: boolean
  raw?: string
  sequence?: string
  code?: string
  baseCode?: number
}

/** Normalize Ctrl+letter independent of active keyboard layout when terminals
 * provide a physical code, and support legacy C0 control-byte encodings too. */
export function controlShortcut(key: ShortcutKey): string | null {
  const physical = key.code?.match(/^Key([A-Z])$/)?.[1]
  if (key.ctrl && physical) return physical.toLowerCase()
  if (key.ctrl && /^[a-z]$/i.test(key.name)) return key.name.toLowerCase()
  if (key.ctrl && ['enter', 'space'].includes(key.name)) return key.name

  const raw = key.raw || key.sequence || ''
  const controlCode = raw.charCodeAt(0)
  if (controlCode >= 1 && controlCode <= 26) {
    return String.fromCharCode(96 + controlCode)
  }
  if (key.ctrl && key.baseCode !== undefined && key.baseCode >= 97 && key.baseCode <= 122) {
    return String.fromCharCode(key.baseCode)
  }
  return null
}

export type TuiScreen = 'boot' | 'setup' | 'gpu-details' | 'gpu-status-details' | 'loading' | 'status' | 'logs' | 'conflict' | 'launch-failed' | 'confirm-stop' | 'error'
export type TuiInputAction =
  | 'close' | 'language' | 'logs' | 'back' | 'gpu-details' | 'open-device'
  | 'gpu-toggle' | 'autostart-toggle' | 'status' | 'loading' | 'stop-request'
  | 'activate' | 'stop-confirm' | 'stop-cancel' | 'stop-select-prev' | 'stop-select-next' | 'stop-activate'
  | 'select-prev' | 'select-next' | 'adjust-prev' | 'adjust-next'
  | 'scroll-up' | 'scroll-down' | 'scroll-page-up' | 'scroll-page-down' | 'scroll-home' | 'scroll-end'
  | 'tab-prev' | 'tab-next' | 'tab-one' | 'tab-two'

export function stopConfirmationActivation(selection: 'confirm' | 'cancel'): 'stop-confirm' | 'stop-cancel' {
  return selection === 'confirm' ? 'stop-confirm' : 'stop-cancel'
}

export function routeTuiInput(
  screen: TuiScreen,
  key: ShortcutKey,
  state: { vmRunning?: boolean; started?: boolean } = {},
): TuiInputAction | null {
  if (key.name === 'escape') return 'close'
  const shortcut = controlShortcut(key)
  const isEnter = ['enter', 'return', 'linefeed', 'kpenter'].includes(key.name) ||
    key.raw === '\r' || key.raw === '\n' || key.sequence === '\r' || key.sequence === '\n'
  if (isEnter || shortcut === 'enter') {
    if (screen === 'setup') return 'activate'
    if (screen === 'status' && state.vmRunning) return 'stop-request'
    if (screen === 'confirm-stop') return 'stop-activate'
    return null
  }
  if (shortcut) {
    if (shortcut === 'v') return 'language'
    if (shortcut === 'l' && screen !== 'boot') return 'logs'
    if (shortcut === 'b') {
      if (screen === 'logs' || screen === 'gpu-details' || screen === 'gpu-status-details' || screen === 'confirm-stop' || screen === 'status' || screen === 'launch-failed') return 'back'
      return null
    }
    if (shortcut === 'd' && (screen === 'setup' || screen === 'status')) return 'gpu-details'
    if (shortcut === 'o' && screen === 'status') return 'open-device'
    if (shortcut === 'g' && (screen === 'setup' || screen === 'gpu-details')) return 'gpu-toggle'
    if (shortcut === 'a' && screen === 'setup') return 'autostart-toggle'
    if (shortcut === 's') {
      if (screen === 'setup') return 'status'
      if (screen === 'status' && state.started && !state.vmRunning) return 'loading'
      if (screen === 'loading') return 'status'
      if (screen === 'launch-failed') return 'status'
      return null
    }
    if (shortcut === 'x' && screen === 'status' && state.vmRunning) return 'stop-request'
    if (screen === 'confirm-stop' && shortcut === 'y') return 'stop-confirm'
    if (screen === 'confirm-stop' && shortcut === 'n') return 'stop-cancel'
    return null
  }
  if (key.name === 'up' || key.name === 'down') {
    const down = key.name === 'down'
    if (screen === 'confirm-stop') return down ? 'stop-select-next' : 'stop-select-prev'
    if (screen === 'setup') return down ? 'select-next' : 'select-prev'
    if (screen === 'status' || screen === 'logs' || screen === 'gpu-details' || screen === 'gpu-status-details') return down ? 'scroll-down' : 'scroll-up'
  }
  if (key.name === 'pageup' && (screen === 'status' || screen === 'logs' || screen === 'gpu-details' || screen === 'gpu-status-details')) return 'scroll-page-up'
  if (key.name === 'pagedown' && (screen === 'status' || screen === 'logs' || screen === 'gpu-details' || screen === 'gpu-status-details')) return 'scroll-page-down'
  if (key.name === 'home' && screen === 'logs') return 'scroll-home'
  if (key.name === 'end' && screen === 'logs') return 'scroll-end'
  if (key.name === 'left' || key.name === 'right') {
    if (screen === 'confirm-stop') return key.name === 'right' ? 'stop-select-next' : 'stop-select-prev'
    if (screen === 'setup') return key.name === 'right' ? 'adjust-next' : 'adjust-prev'
    if (screen === 'gpu-details' || screen === 'gpu-status-details') return key.name === 'right' ? 'tab-next' : 'tab-prev'
  }
  if (key.name === '1' && (screen === 'gpu-details' || screen === 'gpu-status-details')) return 'tab-one'
  if (key.name === '2' && (screen === 'gpu-details' || screen === 'gpu-status-details')) return 'tab-two'
  return null
}

export function logWindow(logs: readonly string[], offset: number, pageSize: number) {
  const size = Math.max(1, Math.floor(pageSize))
  const maxOffset = Math.max(0, logs.length - size)
  const start = Math.max(0, Math.min(maxOffset, Math.floor(offset)))
  return { start, end: Math.min(logs.length, start + size), maxOffset, entries: logs.slice(start, start + size) }
}

export function collectSessionLogs(status: { log: readonly string[]; gpu_services?: Record<string, { diagnostics?: readonly string[] }> } | null): string[] {
  if (!status) return []
  return [
    ...status.log,
    ...Object.entries(status.gpu_services ?? {}).flatMap(([name, service]) =>
      (service.diagnostics ?? []).map((line) => `[${name.toUpperCase()}] ${line}`),
    ),
  ]
}

export function isSessionConflict(message: string): boolean {
  const normalized = message.toLowerCase()
  return normalized.includes('already running') || normalized.includes('already active') ||
    normalized.includes('already occupied') || normalized.includes('уже запущена') ||
    normalized.includes('уже занята') || normalized.includes('другая highnet-сессия')
}

export function launchPhase(status: { running: boolean; launch_done: boolean }): 'launch' | 'device' | 'failed' {
  if (!status.launch_done) return 'launch'
  return status.running ? 'device' : 'failed'
}
