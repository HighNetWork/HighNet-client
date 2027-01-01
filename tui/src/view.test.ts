import { describe, expect, it } from 'bun:test'
import { dashboardFrame } from './view'

describe('dashboard layout', () => {
  it('keeps every framed row within the available terminal width', () => {
    for (const width of [40, 60, 80, 120]) {
      const frame = dashboardFrame(width, 'SETUP', [
        { text: 'GPU BACKENDS', tone: 'section' },
        { text: 'NVIDIA GeForce GTX 1050 Ti — candidate, preflight is not active', tone: 'warning' },
      ])
      expect(frame.every((line) => line.text.length <= Math.max(36, Math.min(100, width)))).toBe(true)
      expect(frame[0]?.text.startsWith('╭')).toBe(true)
      expect(frame.at(-1)?.text.startsWith('╰')).toBe(true)
    }
  })

  it('removes embedded newlines from backend messages so they cannot break the panel', () => {
    const [message] = dashboardFrame(60, 'STATUS', [
      { text: 'backend error\nsecond line', tone: 'error' },
    ]).slice(3, 4)
    expect(message?.text).toContain('backend error second line')
    expect(message?.text).not.toContain('\n')
  })
})
