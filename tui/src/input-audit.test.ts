import { describe, expect, it } from 'bun:test'
import { routeTuiInput, type TuiScreen } from './model'

const key = (name: string) => ({ name })
const ctrl = (name: string) => ({ name, ctrl: true })

describe('displayed TUI keyboard commands invoke their advertised action', () => {
  const cases: Array<[TuiScreen, ReturnType<typeof key>, ReturnType<typeof routeTuiInput>, { vmRunning?: boolean; started?: boolean }?]> = [
    ['boot', key('escape'), 'close'], ['boot', ctrl('v'), 'language'],
    ['setup', key('escape'), 'close'], ['setup', key('up'), 'select-prev'], ['setup', key('down'), 'select-next'],
    ['setup', key('left'), 'adjust-prev'], ['setup', key('right'), 'adjust-next'], ['setup', key('enter'), 'activate'],
    ['setup', ctrl('g'), 'gpu-toggle'], ['setup', ctrl('a'), 'autostart-toggle'], ['setup', ctrl('d'), 'gpu-details'],
    ['setup', ctrl('l'), 'logs'], ['setup', ctrl('s'), 'status'], ['setup', ctrl('v'), 'language'],
    ['gpu-details', key('escape'), 'close'], ['gpu-details', key('left'), 'tab-prev'], ['gpu-details', key('right'), 'tab-next'],
    ['gpu-details', key('1'), 'tab-one'], ['gpu-details', key('2'), 'tab-two'], ['gpu-details', key('up'), 'scroll-up'],
    ['gpu-details', key('down'), 'scroll-down'], ['gpu-details', ctrl('g'), 'gpu-toggle'], ['gpu-details', ctrl('b'), 'back'],
    ['gpu-details', ctrl('l'), 'logs'], ['gpu-details', ctrl('v'), 'language'],
    ['gpu-status-details', key('escape'), 'close'], ['gpu-status-details', key('left'), 'tab-prev'],
    ['gpu-status-details', key('right'), 'tab-next'], ['gpu-status-details', key('1'), 'tab-one'],
    ['gpu-status-details', key('2'), 'tab-two'], ['gpu-status-details', key('up'), 'scroll-up'],
    ['gpu-status-details', key('down'), 'scroll-down'], ['gpu-status-details', ctrl('b'), 'back'],
    ['gpu-status-details', ctrl('l'), 'logs'], ['gpu-status-details', ctrl('v'), 'language'],
    ['loading', key('escape'), 'close'], ['loading', ctrl('l'), 'logs'], ['loading', ctrl('s'), 'status'], ['loading', ctrl('v'), 'language'],
    ['status', key('escape'), 'close'], ['status', key('up'), 'scroll-up'], ['status', key('down'), 'scroll-down'],
    ['status', key('enter'), 'stop-request', { vmRunning: true }], ['status', ctrl('x'), 'stop-request', { vmRunning: true }],
    ['status', ctrl('b'), 'back'], ['status', ctrl('d'), 'gpu-details'], ['status', ctrl('l'), 'logs'],
    ['status', ctrl('o'), 'open-device'], ['status', ctrl('v'), 'language'],
    ['logs', key('escape'), 'close'], ['logs', key('up'), 'scroll-up'], ['logs', key('down'), 'scroll-down'],
    ['logs', key('pageup'), 'scroll-page-up'], ['logs', key('pagedown'), 'scroll-page-down'],
    ['logs', key('home'), 'scroll-home'], ['logs', key('end'), 'scroll-end'], ['logs', ctrl('b'), 'back'], ['logs', ctrl('l'), 'logs'], ['logs', ctrl('v'), 'language'],
    ['conflict', key('escape'), 'close'], ['conflict', ctrl('v'), 'language'], ['conflict', ctrl('l'), 'logs'],
    ['launch-failed', key('escape'), 'close'], ['launch-failed', ctrl('l'), 'logs'],
    ['launch-failed', ctrl('s'), 'status'], ['launch-failed', ctrl('b'), 'back'], ['launch-failed', ctrl('v'), 'language'],
    ['confirm-stop', key('escape'), 'close'], ['confirm-stop', key('left'), 'stop-select-prev'],
    ['confirm-stop', key('right'), 'stop-select-next'], ['confirm-stop', key('up'), 'stop-select-prev'],
    ['confirm-stop', key('down'), 'stop-select-next'], ['confirm-stop', key('enter'), 'stop-activate'],
    ['confirm-stop', ctrl('l'), 'logs'], ['confirm-stop', ctrl('b'), 'back'], ['confirm-stop', ctrl('y'), 'stop-confirm'],
    ['confirm-stop', ctrl('n'), 'stop-cancel'], ['confirm-stop', ctrl('v'), 'language'],
    ['error', key('escape'), 'close'], ['error', ctrl('v'), 'language'], ['error', ctrl('l'), 'logs'],
  ]

  it('routes each displayed command to the expected handler', () => {
    for (const [screen, input, expected, state] of cases) {
      expect(routeTuiInput(screen, input, state)).toBe(expected)
    }
  })

  it('does not duplicate a screen/key case in the advertised-route matrix', () => {
    const identities = cases.map(([screen, input]) => `${screen}:${input.ctrl ? 'ctrl+' : ''}${input.name}`)
    expect(new Set(identities).size).toBe(identities.length)
  })

  it('audits every Ctrl+A–Z chord on every screen and its physical-key form', () => {
    const screens: TuiScreen[] = [
      'boot', 'setup', 'gpu-details', 'gpu-status-details', 'loading', 'status',
      'logs', 'conflict', 'launch-failed', 'confirm-stop', 'error',
    ]
    const letters = 'abcdefghijklmnopqrstuvwxyz'
    const safeState = { vmRunning: true, started: true }

    for (const screen of screens) {
      for (const letter of letters) {
        const expected = cases.find(([caseScreen, input]) =>
          caseScreen === screen && input.ctrl === true && input.name === letter,
        )?.[2] ?? null

        const logicalResult = routeTuiInput(screen, { name: letter, ctrl: true }, safeState)
        const physicalResult = routeTuiInput(screen, { name: letter.toUpperCase(), ctrl: true, code: `Key${letter.toUpperCase()}` }, safeState)
        if (logicalResult !== expected || physicalResult !== expected) {
          throw new Error(`${screen} Ctrl+${letter.toUpperCase()}: expected ${expected}, logical ${logicalResult}, physical ${physicalResult}`)
        }
        expect(logicalResult).toBe(expected)
        expect(physicalResult).toBe(expected)
      }
    }
  })

  it('does not accidentally treat Space as Enter on any screen', () => {
    const screens: TuiScreen[] = ['boot', 'setup', 'gpu-details', 'gpu-status-details', 'loading', 'status', 'logs', 'conflict', 'launch-failed', 'confirm-stop', 'error']
    for (const screen of screens) {
      expect(routeTuiInput(screen, key('space'), { vmRunning: true, started: true })).toBeNull()
    }
  })

  it('only makes Enter a stop request on the status screen while the VM is running', () => {
    expect(routeTuiInput('status', key('enter'), { vmRunning: false })).toBeNull()
    expect(routeTuiInput('status', key('enter'), { vmRunning: true })).toBe('stop-request')
  })
})
