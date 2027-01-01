import { describe, expect, it } from 'bun:test'
import { classifyLogLine } from './ui-components'

describe('structured log entries', () => {
  it('parses timestamped level prefixes', () => {
    expect(classifyLogLine('2026-02-01 10:11:12 [WARN] GPU service retry')).toEqual({
      time: '2026-02-01 10:11:12',
      level: 'warning',
      message: 'GPU service retry',
    })
  })

  it('classifies unstructured VM log lines without dropping their content', () => {
    expect(classifyLogLine('QEMU device initialization failed')).toEqual({
      level: 'error',
      message: 'QEMU device initialization failed',
    })
  })
})
