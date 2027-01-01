import { describe, expect, it } from 'bun:test'
import { adjustRange, canEnableGpuSharing, collectSessionLogs, controlShortcut, isSessionConflict, launchPhase, logWindow, moveSelection, mustConfirmExit, routeTuiInput, stopConfirmationActivation } from './model'

describe('HighNet TUI interaction model', () => {
  it('moves setup selection and wraps at both ends', () => {
    expect(moveSelection(0, -1, 7)).toBe(6)
    expect(moveSelection(6, 1, 7)).toBe(0)
  })

  it('clamps resource changes to host-provided bounds', () => {
    expect(adjustRange(2048, 1, 256, 2048, 4096)).toBe(2304)
    expect(adjustRange(4096, 1, 256, 2048, 4096)).toBe(4096)
    expect(adjustRange(2048, -1, 256, 2048, 4096)).toBe(2048)
  })

  it('does not enable GPU sharing without a backend candidate but allows disabling it', () => {
    expect(canEnableGpuSharing(true, false)).toBe(false)
    expect(canEnableGpuSharing(true, true)).toBe(true)
    expect(canEnableGpuSharing(false, false)).toBe(true)
  })

  it('normalizes Ctrl shortcuts across key names, physical codes, and control bytes', () => {
    expect(controlShortcut({ name: 'q', ctrl: true })).toBe('q')
    expect(controlShortcut({ name: 'ф', ctrl: true, code: 'KeyQ' })).toBe('q')
    expect(controlShortcut({ name: 's', raw: '\u0013' })).toBe('s')
    expect(controlShortcut({ name: 'enter', ctrl: true })).toBe('enter')
    expect(controlShortcut({ name: 'q' })).toBeNull()
  })

  it('maps all visible TUI screen commands to an input action and keeps Escape global', () => {
    const ctrl = (name: string) => ({ name, ctrl: true })
    const key = (name: string) => ({ name })
    const screens = ['boot', 'setup', 'gpu-details', 'gpu-status-details', 'loading', 'status', 'logs', 'conflict', 'launch-failed', 'confirm-stop', 'error'] as const
    for (const screen of screens) {
      expect(routeTuiInput(screen, key('escape'))).toBe('close')
      expect(routeTuiInput(screen, ctrl('v'))).toBe('language')
    }

    expect(routeTuiInput('boot', ctrl('v'))).toBe('language')
    expect(routeTuiInput('setup', key('up'))).toBe('select-prev')
    expect(routeTuiInput('setup', key('down'))).toBe('select-next')
    expect(routeTuiInput('setup', key('left'))).toBe('adjust-prev')
    expect(routeTuiInput('setup', key('right'))).toBe('adjust-next')
    expect(routeTuiInput('setup', key('enter'))).toBe('activate')
    expect(routeTuiInput('setup', ctrl('g'))).toBe('gpu-toggle')
    expect(routeTuiInput('setup', ctrl('a'))).toBe('autostart-toggle')
    expect(routeTuiInput('setup', ctrl('d'))).toBe('gpu-details')
    expect(routeTuiInput('setup', ctrl('l'))).toBe('logs')
    expect(routeTuiInput('setup', ctrl('s'))).toBe('status')
    expect(routeTuiInput('setup', ctrl('v'))).toBe('language')

    expect(routeTuiInput('status', key('down'), { vmRunning: true })).toBe('scroll-down')
    expect(routeTuiInput('status', key('enter'), { vmRunning: true })).toBe('stop-request')
    expect(routeTuiInput('status', ctrl('x'), { vmRunning: true })).toBe('stop-request')
    expect(routeTuiInput('status', ctrl('d'))).toBe('gpu-details')
    expect(routeTuiInput('status', ctrl('o'))).toBe('open-device')
    expect(routeTuiInput('status', ctrl('b'))).toBe('back')
    expect(routeTuiInput('status', ctrl('s'), { started: true, vmRunning: false })).toBe('loading')
    expect(routeTuiInput('status', key('pageup'))).toBe('scroll-page-up')
    expect(routeTuiInput('status', ctrl('l'))).toBe('logs')

    for (const screen of ['gpu-details', 'gpu-status-details'] as const) {
      expect(routeTuiInput(screen, key('left'))).toBe('tab-prev')
      expect(routeTuiInput(screen, key('right'))).toBe('tab-next')
      expect(routeTuiInput(screen, key('1'))).toBe('tab-one')
      expect(routeTuiInput(screen, key('2'))).toBe('tab-two')
      expect(routeTuiInput(screen, key('pageup'))).toBe('scroll-page-up')
      expect(routeTuiInput(screen, key('down'))).toBe('scroll-down')
      expect(routeTuiInput(screen, ctrl('b'))).toBe('back')
    }
    expect(routeTuiInput('gpu-details', ctrl('g'))).toBe('gpu-toggle')

    expect(routeTuiInput('loading', ctrl('l'))).toBe('logs')
    expect(routeTuiInput('loading', ctrl('s'))).toBe('status')
    expect(routeTuiInput('launch-failed', ctrl('b'))).toBe('back')
    expect(routeTuiInput('launch-failed', ctrl('s'))).toBe('status')
    expect(routeTuiInput('launch-failed', ctrl('l'))).toBe('logs')
    expect(routeTuiInput('logs', key('home'))).toBe('scroll-home')
    expect(routeTuiInput('logs', key('end'))).toBe('scroll-end')
    expect(routeTuiInput('logs', key('pagedown'))).toBe('scroll-page-down')
    expect(routeTuiInput('logs', ctrl('b'))).toBe('back')
    expect(routeTuiInput('loading', key('down'))).toBeNull()
    expect(routeTuiInput('conflict', ctrl('b'))).toBeNull()
    expect(routeTuiInput('confirm-stop', key('enter'))).toBe('stop-activate')
    expect(routeTuiInput('confirm-stop', key('return'))).toBe('stop-activate')
    expect(routeTuiInput('confirm-stop', key('linefeed'))).toBe('stop-activate')
    expect(routeTuiInput('confirm-stop', key('kpenter'))).toBe('stop-activate')
    expect(routeTuiInput('confirm-stop', { name: '', raw: '\r' })).toBe('stop-activate')
    expect(routeTuiInput('confirm-stop', key('left'))).toBe('stop-select-prev')
    expect(routeTuiInput('confirm-stop', key('right'))).toBe('stop-select-next')
    expect(routeTuiInput('confirm-stop', key('up'))).toBe('stop-select-prev')
    expect(routeTuiInput('confirm-stop', key('down'))).toBe('stop-select-next')
    expect(routeTuiInput('confirm-stop', ctrl('y'))).toBe('stop-confirm')
    expect(routeTuiInput('confirm-stop', ctrl('n'))).toBe('stop-cancel')
    expect(routeTuiInput('confirm-stop', ctrl('b'))).toBe('back')
    expect(routeTuiInput('error', key('enter'))).toBeNull()
    expect(routeTuiInput('setup', key('q'))).toBeNull()
    expect(routeTuiInput('setup', ctrl('q'))).toBeNull()
  })

  it('runs ten distinct keyboard scenarios on every screen', () => {
    const cases = [
      { screen: 'boot', expected: ['close', 'language', null, null, null, null, null, null, null, null] },
      { screen: 'setup', expected: ['close', 'language', 'logs', null, 'activate', 'select-prev', 'select-next', null, 'adjust-prev', 'adjust-next'] },
      { screen: 'gpu-details', expected: ['close', 'language', 'logs', 'back', null, 'scroll-up', 'scroll-down', 'scroll-page-up', 'tab-prev', 'tab-next'] },
      { screen: 'gpu-status-details', expected: ['close', 'language', 'logs', 'back', null, 'scroll-up', 'scroll-down', 'scroll-page-up', 'tab-prev', 'tab-next'] },
      { screen: 'loading', expected: ['close', 'language', 'logs', null, null, null, null, null, null, null] },
      { screen: 'status', expected: ['close', 'language', 'logs', 'back', 'stop-request', 'scroll-up', 'scroll-down', 'scroll-page-up', null, null] },
      { screen: 'logs', expected: ['close', 'language', 'logs', 'back', null, 'scroll-up', 'scroll-down', 'scroll-page-up', null, null] },
      { screen: 'conflict', expected: ['close', 'language', 'logs', null, null, null, null, null, null, null] },
      { screen: 'launch-failed', expected: ['close', 'language', 'logs', 'back', null, null, null, null, null, null] },
      { screen: 'confirm-stop', expected: ['close', 'language', 'logs', 'back', 'stop-activate', 'stop-select-prev', 'stop-select-next', null, 'stop-select-prev', 'stop-select-next'] },
      { screen: 'error', expected: ['close', 'language', 'logs', null, null, null, null, null, null, null] },
    ] as const
    const inputs = [
      { name: 'escape' }, { name: 'v', ctrl: true }, { name: 'l', ctrl: true }, { name: 'b', ctrl: true },
      { name: 'enter' }, { name: 'up' }, { name: 'down' }, { name: 'pageup' }, { name: 'left' }, { name: 'right' },
    ]
    for (const { screen, expected } of cases) {
      expect(expected).toHaveLength(10)
      inputs.forEach((input, index) => {
        expect(routeTuiInput(screen, input, { vmRunning: true, started: true })).toBe(expected[index])
      })
    }
  })

  it('activates only the selected stop confirmation action with Enter', () => {
    expect(stopConfirmationActivation('confirm')).toBe('stop-confirm')
    expect(stopConfirmationActivation('cancel')).toBe('stop-cancel')
  })

  it('requires an exit/stop confirmation while VM launch or runtime is active', () => {
    expect(mustConfirmExit(false, false)).toBe(false)
    expect(mustConfirmExit(true, false)).toBe(true)
    expect(mustConfirmExit(false, true)).toBe(true)
  })

  it('paginates logs in their own bounded view', () => {
    const logs = Array.from({ length: 25 }, (_, index) => `line ${index + 1}`)
    expect(logWindow(logs, 999, 10)).toMatchObject({ start: 15, end: 25, maxOffset: 15 })
    expect(logWindow(logs, -5, 10).entries[0]).toBe('line 1')
    expect(logWindow([], 0, 10).entries).toEqual([])
  })

  it('keeps GPU runtime diagnostics in the separate session log stream', () => {
    expect(collectSessionLogs({
      log: ['QEMU ready'],
      gpu_services: { llama: { diagnostics: ['CUDA backend loaded'] } },
    })).toEqual(['QEMU ready', '[LLAMA] CUDA backend loaded'])
    expect(collectSessionLogs(null)).toEqual([])
  })

  it('distinguishes existing-session conflicts and GUI-equivalent launch phases', () => {
    expect(isSessionConflict('VM уже запущена')).toBe(true)
    expect(isSessionConflict('HighNet API port is already occupied')).toBe(true)
    expect(isSessionConflict('CUDA initialization failed')).toBe(false)
    expect(launchPhase({ launch_done: false, running: false })).toBe('launch')
    expect(launchPhase({ launch_done: true, running: true })).toBe('device')
    expect(launchPhase({ launch_done: true, running: false })).toBe('failed')
  })
})
