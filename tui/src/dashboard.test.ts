import { describe, expect, it } from 'bun:test'
import { createTestRenderer } from '@opentui/core/testing'
import { arrangeCards, Dashboard } from './dashboard'
import type { ViewCard } from './view'

const cards: ViewCard[] = [
  { title: 'State', rows: [] },
  { title: 'GPU', rows: [] },
  { title: 'Device', rows: [] },
]

describe('responsive dashboard layout', () => {
  it('stacks cards on narrow terminals', () => {
    expect(arrangeCards(cards, 80, 'VM STATUS').map((row) => row.map((card) => card.title)))
      .toEqual([['State'], ['GPU'], ['Device']])
  })

  it('pairs status cards on wide terminals without dropping an odd final card', () => {
    expect(arrangeCards(cards, 120, 'VM STATUS').map((row) => row.map((card) => card.title)))
      .toEqual([['State', 'GPU'], ['Device']])
  })

  it('keeps long logs full-width even on wide terminals', () => {
    expect(arrangeCards(cards, 160, 'VM LOGS').map((row) => row.map((card) => card.title)))
      .toEqual([['State'], ['GPU'], ['Device']])
  })

  it('gives QR codes a full-width row so the quiet zone and matrix are not clipped', () => {
    const withQr: ViewCard[] = [
      { title: 'State', rows: [] },
      { title: 'GPU', rows: [] },
      { title: 'Device', rows: [] },
      { title: 'Pairing QR', rows: [], qrValue: 'https://example.test/a-long-device-pairing-url' },
    ]
    expect(arrangeCards(withQr, 120, 'VM STATUS').map((row) => row.map((card) => card.title)))
      .toEqual([['State', 'GPU'], ['Device'], ['Pairing QR']])
  })

  it('paints the header, card content, and key hints into the terminal frame', async () => {
    const test = await createTestRenderer({ width: 100, height: 30 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'TEST SCREEN',
        cards: [{ title: 'BACKEND STATUS', rows: [{ text: 'Visible diagnostic content', tone: 'success' }] }],
        footer: 'Q Quit',
        language: 'en',
        width: 100,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      expect(frame).toContain('TEST SCREEN')
      expect(frame).toContain('BACKEND STATUS')
      expect(frame).toContain('Visible diagnostic content')
      expect(frame).toContain('Q Quit')
    } finally {
      await test.dispose()
    }
  })

  it('clears splash-only rows when switching to the shorter setup screen', async () => {
    const test = await createTestRenderer({ width: 110, height: 34 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'HIGHNET',
        cards: [{ title: 'SPLASH', rows: [
          { text: 'SPLASH-ONLY-LOGO-ROW-ONE', tone: 'title' },
          { text: 'SPLASH-ONLY-LOGO-ROW-TWO', tone: 'title' },
          { text: 'SPLASH-ONLY-LOGO-ROW-THREE', tone: 'title' },
          ...Array.from({ length: 40 }, (_, index) => ({ text: `Splash pipeline ${index + 1}`, tone: 'muted' as const })),
          { text: 'Startup is preparing the dashboard.', tone: 'normal' },
        ], progress: { value: 0, total: 3, label: 'SPLASH-ONLY-PROGRESS', active: true }, steps: [
          { label: 'SPLASH-ONLY-STEP', detail: 'Splash startup detail', state: 'active' },
        ] }],
        footer: 'Q Exit', language: 'en', width: 110,
      })
      await test.flush()
      expect(test.captureCharFrame()).toContain('SPLASH-ONLY-LOGO-ROW-THREE')
      dashboard.scrollTo(Number.POSITIVE_INFINITY)
      await test.flush()

      dashboard.update({
        title: 'NODE SETUP',
        cards: [{ title: 'NODE OVERVIEW', rows: [{ text: 'Setup page is ready.', tone: 'normal' }] }],
        footer: 'Q Quit', language: 'en', width: 110,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      expect(frame).toContain('Setup page is ready.')
      expect(frame).not.toContain('SPLASH-ONLY-LOGO-ROW')
    } finally {
      await test.dispose()
    }
  })

  it('renders a QR code as native terminal glyphs inside its card', async () => {
    const test = await createTestRenderer({ width: 110, height: 64 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'VM STATUS',
        cards: [{
          title: 'DEVICE QR',
          rows: [{ text: 'Scan with Telegram to link this device.', tone: 'muted' }],
          qrValue: 'https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=test-device-123',
          qrLink: 'Telegram link: https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=test-device-123',
        }],
        footer: 'Q Quit',
        language: 'en',
        width: 110,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      expect(frame).toContain('DEVICE QR')
      expect(frame).toContain('Scan with Telegram')
      expect(frame).toContain('▀')
      expect(frame).toContain('▄')
      expect(frame).toContain('Telegram link: https://t.me/HighNetBot/HighNetwork')
    } finally {
      await test.dispose()
    }
  })

  it('renders structured GPU data in aligned terminal table columns', async () => {
    const test = await createTestRenderer({ width: 110, height: 24 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'GPU STATUS',
        cards: [{
          title: 'RPC SERVICE HEALTH',
          rows: [],
          progress: { value: 1, total: 3, label: 'Startup sequence', active: true },
          table: {
            headers: ['SERVICE', 'STATE', 'BACKEND / DEVICE'],
            rows: [['LUPINE', 'READY', 'CUDA · Test GPU']],
            tones: ['success'],
          },
        }],
        footer: 'B Back',
        language: 'en',
        width: 110,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      expect(frame).toContain('RPC SERVICE HEALTH')
      expect(frame).toContain('SERVICE')
      expect(frame).toContain('LUPINE')
      expect(frame).toContain('CUDA')
    } finally {
      await test.dispose()
    }
  })

  it('renders a centered dialog card for destructive confirmations', async () => {
    const test = await createTestRenderer({ width: 100, height: 34 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'STOP NODE',
        cards: [{ title: 'CONFIRM STOP', variant: 'dialog', rows: [{ text: 'Stop the virtual machine?', tone: 'warning' }] }],
        footer: 'Enter Confirm · Esc Cancel',
        language: 'en',
        width: 100,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      expect(frame).toContain('CONFIRM STOP')
      expect(frame).toContain('Stop the virtual machine?')
      expect(frame).toContain('Esc Cancel')
    } finally {
      await test.dispose()
    }
  })

  it('activates a stop action when clicked with the left mouse button', async () => {
    const test = await createTestRenderer({ width: 90, height: 24, useMouse: true })
    const activated: string[] = []
    try {
      const dashboard = new Dashboard(test.renderer, (actionId) => activated.push(actionId))
      dashboard.update({
        title: 'VM STATUS',
        cards: [{
          title: 'VM STATE',
          rows: [],
          controls: [{ kind: 'action', controlId: 'stop-vm', label: 'Stop virtual machine', selected: false, tone: 'warning' }],
        }],
        footer: 'Enter / X Stop', language: 'en', width: 90,
      })
      await test.flush()
      const frame = test.captureCharFrame().split('\n')
      const row = frame.findIndex((line) => line.includes('Stop virtual machine'))
      expect(row).toBeGreaterThanOrEqual(0)
      const column = frame[row]!.indexOf('Stop virtual machine')
      await test.mockMouse.click(column, row)
      await test.flush()
      expect(activated).toEqual(['stop-vm'])
    } finally {
      await test.dispose()
    }
  })

  it('activates a GPU details tab with the mouse', async () => {
    const test = await createTestRenderer({ width: 90, height: 24, useMouse: true })
    const activated: string[] = []
    try {
      const dashboard = new Dashboard(test.renderer, (controlId) => activated.push(controlId))
      dashboard.update({
        title: 'GPU PREFLIGHT',
        cards: [{ title: 'DETAILS', rows: [], tabs: [
          { label: 'Candidates', key: '1', selected: true },
          { label: 'Details', key: '2', selected: false },
        ] }],
        footer: 'Left / Right Switch', language: 'en', width: 90,
      })
      await test.flush()
      const frame = test.captureCharFrame().split('\n')
      const row = frame.findIndex((line) => line.includes('Details  2'))
      expect(row).toBeGreaterThanOrEqual(0)
      const column = frame[row]!.indexOf('Details')
      await test.mockMouse.click(column, row)
      await test.flush()
      expect(activated).toEqual(['tab:2'])
    } finally {
      await test.dispose()
    }
  })

  it('activates a setup toggle with the mouse', async () => {
    const test = await createTestRenderer({ width: 90, height: 24, useMouse: true })
    const activated: string[] = []
    try {
      const dashboard = new Dashboard(test.renderer, (controlId) => activated.push(controlId))
      dashboard.update({
        title: 'NODE SETUP',
        cards: [{ title: 'GPU', rows: [], controls: [{ kind: 'toggle', controlId: 'gpu', label: 'GPU sharing', checked: false, selected: true }] }],
        footer: 'Enter Toggle', language: 'en', width: 90,
      })
      await test.flush()
      const frame = test.captureCharFrame().split('\n')
      const row = frame.findIndex((line) => line.includes('GPU sharing'))
      expect(row).toBeGreaterThanOrEqual(0)
      const column = frame[row]!.indexOf('GPU sharing')
      await test.mockMouse.click(column, row)
      await test.flush()
      expect(activated).toEqual(['gpu'])
    } finally {
      await test.dispose()
    }
  })

  it('exposes mouse actions for stop confirmation and cancellation', async () => {
    const test = await createTestRenderer({ width: 90, height: 24, useMouse: true })
    const activated: string[] = []
    try {
      const dashboard = new Dashboard(test.renderer, (controlId) => activated.push(controlId))
      dashboard.update({
        title: 'STOP NODE',
        cards: [{ title: 'CONFIRM STOP', variant: 'dialog', rows: [], controls: [
          { kind: 'action', controlId: 'stop-confirm', label: 'Confirm stop', selected: true, tone: 'warning', hint: 'Enter' },
          { kind: 'action', controlId: 'stop-cancel', label: 'Cancel', selected: false, tone: 'action', hint: '← / →' },
        ] }],
        footer: 'Enter Confirm stop  Ctrl+B Cancel', language: 'en', width: 90,
      })
      await test.flush()
      const frame = test.captureCharFrame().split('\n')
      for (const [label, expected] of [['Confirm stop', 'stop-confirm'], ['Cancel', 'stop-cancel']]) {
        const row = frame.findIndex((line) => line.includes(label))
        expect(row).toBeGreaterThanOrEqual(0)
        await test.mockMouse.click(frame[row]!.indexOf(label), row)
      }
      expect(activated).toEqual(['stop-confirm', 'stop-cancel'])
      expect(frame.join('\n')).toMatch(/Cancel\s+← \/ →/)
      expect(frame.join('\n')).not.toMatch(/Cancel\s+Enter/)
    } finally {
      await test.dispose()
    }
  })

  it('scrolls the selected setup card into the viewport', async () => {
    const test = await createTestRenderer({ width: 80, height: 18 })
    try {
      const dashboard = new Dashboard(test.renderer)
      const cards = [
        { title: 'NODE OVERVIEW', rows: [{ text: 'Top of page', tone: 'normal' as const }] },
        { title: 'VM RESOURCE ALLOCATION', rows: [{ text: 'Resource controls', tone: 'normal' as const }] },
        { title: 'GPU ACCELERATION', rows: [{ text: 'GPU content', tone: 'normal' as const }] },
        { title: 'STARTUP OPTIONS', rows: [{ text: 'Autostart content', tone: 'normal' as const }] },
        { title: 'ACTIONS', rows: [{ text: 'Start and status actions', tone: 'normal' as const }] },
      ]
      for (const title of ['NODE OVERVIEW', 'GPU ACCELERATION', 'STARTUP OPTIONS', 'ACTIONS']) {
        dashboard.update({ title: 'NODE SETUP', cards, footer: 'Navigate', language: 'en', width: 80, revealCard: title })
        await test.flush()
        const frame = test.captureCharFrame()
        expect(frame).toContain(title)
        expect(frame).not.toContain('ot_scene_scroll_to')
      }
      expect(test.captureCharFrame()).toContain('Start and status actions')
    } finally {
      await test.dispose()
    }
  })

  it('keeps keyboard hints in the bottom footer on a short terminal', async () => {
    const test = await createTestRenderer({ width: 52, height: 10 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'NODE SETUP', cards: [{ title: 'Setup', rows: [{ text: 'Scrollable content', tone: 'normal' }] }],
        footer: 'Enter Activate  Esc Close TUI  Ctrl+V Language', language: 'en', width: 52,
      })
      await test.flush()
      const lines = test.captureCharFrame().split('\n')
      const footerRow = lines.findIndex((line) => line.includes('Enter Activate'))
      expect(footerRow).toBeGreaterThanOrEqual(0)
      expect(footerRow).toBeGreaterThan(lines.length - 4)
      expect(lines[footerRow]).toContain('Esc Close TUI')
    } finally {
      await test.dispose()
    }
  })

  it('renders muted copy with readable color instead of dimming it', async () => {
    const test = await createTestRenderer({ width: 60, height: 12 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'CONTRAST CHECK',
        cards: [{ title: 'DETAILS', rows: [{ text: 'Readable muted text', tone: 'muted' }] }],
        footer: 'Esc Close', language: 'en', width: 60,
      })
      await test.flush()
      const span = test.captureSpans().lines.flatMap((line) => line.spans).find((item) => item.text.includes('Readable muted text'))
      expect(span).toBeDefined()
      expect([span!.fg.r, span!.fg.g, span!.fg.b].map((value) => Math.round(value * 255))).toEqual([203, 213, 225])
      expect(span!.attributes & 2).toBe(0) // OpenTUI TextAttributes.DIM
    } finally {
      await test.dispose()
    }
  })

  it('moves to both ends of overflowing log content without passing infinities to native scrolling', async () => {
    const test = await createTestRenderer({ width: 52, height: 12 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'VM LOGS',
        cards: [{ title: 'LOGS', rows: Array.from({ length: 30 }, (_, index) => ({ text: `Log line ${index}`, tone: 'normal' as const })) }],
        footer: 'Ctrl+B Back', language: 'en', width: 52,
      })
      await test.flush()
      expect(() => dashboard.scrollTo(Number.POSITIVE_INFINITY)).not.toThrow()
      await test.flush()
      const endFrame = test.captureCharFrame()
      expect(endFrame).toContain('Log line 29')
      expect(endFrame).not.toContain('Log line 0')

      expect(() => dashboard.scrollTo(Number.NEGATIVE_INFINITY)).not.toThrow()
      await test.flush()
      const homeFrame = test.captureCharFrame()
      expect(homeFrame).toContain('Log line 0')
      expect(homeFrame).not.toContain('Log line 29')
    } finally {
      await test.dispose()
    }
  })

  it('composes native controls, tabs, progress steps and structured logs', async () => {
    const test = await createTestRenderer({ width: 110, height: 40 })
    try {
      const dashboard = new Dashboard(test.renderer)
      dashboard.update({
        title: 'COMPONENTS',
        cards: [{
          title: 'INTERACTIVE PANEL',
          rows: [],
          progress: { value: 1, total: 3, label: 'Startup sequence', active: true },
          tabs: [
            { label: 'Health', key: '1', selected: true },
            { label: 'Diagnostics', key: '2', selected: false },
          ],
          controls: [
            { kind: 'range', label: 'Memory', value: 4096, min: 1024, max: 8192, unit: 'MB', selected: true },
            { kind: 'toggle', label: 'GPU sharing', checked: true, selected: false },
            { kind: 'action', label: 'Start virtual machine', selected: false },
          ],
          steps: [{ label: 'Virtual machine', detail: 'QEMU ready', state: 'complete' }, { label: 'Device API', detail: 'Waiting', state: 'active' }],
          logs: [{ time: '12:00:00', level: 'warning', message: 'GPU retry' }],
        }],
        footer: 'Q Quit',
        language: 'en',
        width: 110,
      })
      await test.flush()
      const frame = test.captureCharFrame()
      for (const text of ['INTERACTIVE PANEL', 'Startup sequence', '1/3', 'Health', 'Diagnostics', 'Memory', '4096 MB', 'GPU sharing', 'ON', 'Start virtual machine', 'Virtual machine', 'Device API', 'WARNING', 'GPU retry']) {
        expect(frame).toContain(text)
      }
    } finally {
      await test.dispose()
    }
  })
})
