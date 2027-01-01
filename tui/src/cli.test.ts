import { describe, expect, test } from 'bun:test'
import { CLI_USAGE, formatVersion, parseCliArgs } from './cli'

describe('HighNet TUI command line', () => {
  test('starts the interactive console without arguments', () => {
    expect(parseCliArgs([])).toEqual({ kind: 'run' })
  })

  test('prints help without starting the interactive console', () => {
    expect(parseCliArgs(['--help'])).toEqual({ kind: 'help' })
    expect(parseCliArgs(['-h'])).toEqual({ kind: 'help' })
    expect(CLI_USAGE).toContain('--version')
  })

  test('handles version and rejects unsupported arguments', () => {
    expect(parseCliArgs(['--version'])).toEqual({ kind: 'version' })
    expect(formatVersion('1.0.3')).toBe('HighNetTUI 1.0.3')
    expect(parseCliArgs(['--help', '--version']).kind).toBe('error')
    expect(parseCliArgs(['--bogus'])).toEqual({ kind: 'error', message: 'Unknown or conflicting option: --bogus' })
    expect(parseCliArgs(['unexpected'])).toEqual({ kind: 'error', message: 'Unexpected positional arguments: unexpected' })
  })
})
