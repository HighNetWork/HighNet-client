import { describe, expect, it } from 'bun:test'
import { createTestRenderer } from '@opentui/core/testing'
import { HighNetTui } from './main'

function makeTui(stop: () => Promise<{ ok: boolean }>) {
  const tui = new HighNetTui('http://127.0.0.1:8765') as any
  tui.screen = 'confirm-stop'
  tui.status = { running: true }
  tui.api = { stop }
  tui.render = () => {}
  return tui
}

describe('HighNet TUI stop-confirm keyboard flow', () => {
  it('does not let background status refresh replace Setup or stop confirmation', async () => {
    for (const screen of ['setup', 'confirm-stop', 'gpu-details', 'gpu-status-details'] as const) {
      const tui = makeTui(async () => ({ ok: true }))
      tui.screen = screen
      tui.started = true
      tui.api = {
        status: async () => ({ running: true }),
        deviceStatus: async () => ({ available: true }),
      }
      await tui.refreshStatus()
      expect(tui.screen).toBe(screen)
    }
  })

  it('returns from Logs to Confirm Stop when Ctrl+L was opened from the stop prompt', () => {
    const tui = makeTui(async () => ({ ok: true }))
    tui.performInputAction('logs')
    expect(tui.screen).toBe('logs')
    tui.performInputAction('back')
    expect(tui.screen).toBe('confirm-stop')
  })

  it('returns from Logs to each source detail screen and keeps the original return target on repeated Ctrl+L', () => {
    for (const screen of ['gpu-details', 'gpu-status-details'] as const) {
      const tui = makeTui(async () => ({ ok: true }))
      tui.screen = screen
      tui.performInputAction('logs')
      tui.performInputAction('back')
      expect(tui.screen).toBe(screen)
    }

    const tui = makeTui(async () => ({ ok: true }))
    tui.screen = 'logs'
    tui.logsReturnScreen = 'gpu-status-details'
    tui.performInputAction('logs')
    tui.performInputAction('back')
    expect(tui.screen).toBe('gpu-status-details')
  })

  it('sends one stop request when Enter confirms the default selection', async () => {
    let calls = 0
    const tui = makeTui(async () => { calls += 1; return { ok: true } })
    tui.onKey({ name: 'enter' })
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(calls).toBe(1)
    expect(tui.screen).toBe('setup')
    expect(tui.status).toBeNull()
    expect(tui.message).toBe('VM stop requested.')
  })

  it('handles the real OpenTUI RETURN and LINEFEED events as Enter', async () => {
    for (const [key, expectedCalls] of [['RETURN', 1], ['LINEFEED', 1], [' ', 0]] as const) {
      const test = await createTestRenderer({ width: 80, height: 24 })
      let calls = 0
      try {
        const tui = makeTui(async () => { calls += 1; return { ok: true } })
        test.renderer.keyInput.on('keypress', tui.onKey)
        test.mockInput.pressKey(key)
        await new Promise((resolve) => setTimeout(resolve, 0))
        expect(calls).toBe(expectedCalls)
      } finally {
        await test.dispose()
      }
    }
  })

  it('routes a parsed Enter event correctly on every screen', async () => {
    const cases = [
      ['boot', 'boot'], ['setup', 'setup'], ['gpu-details', 'gpu-details'],
      ['gpu-status-details', 'gpu-status-details'], ['loading', 'loading'], ['status', 'confirm-stop'],
      ['logs', 'logs'], ['conflict', 'conflict'], ['launch-failed', 'launch-failed'],
      ['confirm-stop', 'setup'], ['error', 'error'],
    ] as const
    for (const [screen, expectedScreen] of cases) {
      const test = await createTestRenderer({ width: 80, height: 24 })
      try {
        const tui = makeTui(async () => ({ ok: true }))
        tui.screen = screen
        test.renderer.keyInput.on('keypress', tui.onKey)
        test.mockInput.pressKey('RETURN')
        await new Promise((resolve) => setTimeout(resolve, 0))
        expect(tui.screen).toBe(expectedScreen)
      } finally {
        await test.dispose()
      }
    }
  })

  it('does not stop when arrows select Cancel and Enter activates it', () => {
    let calls = 0
    const tui = makeTui(async () => { calls += 1; return { ok: true } })
    tui.onKey({ name: 'right' })
    expect(tui.stopConfirmationSelection).toBe('cancel')
    tui.onKey({ name: 'enter' })
    expect(calls).toBe(0)
    expect(tui.screen).toBe('status')
    expect(tui.message).toBe('Stop cancelled.')
  })

  it('returns to status and reports a backend stop failure', async () => {
    const tui = makeTui(async () => { throw new Error('test stop failure') })
    tui.onKey({ name: 'enter' })
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(tui.screen).toBe('status')
    expect(tui.message).toBe('Stop failed: test stop failure')
  })
})
