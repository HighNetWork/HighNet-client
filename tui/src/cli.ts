export type CliRequest =
  | { kind: 'run' }
  | { kind: 'help' }
  | { kind: 'version' }
  | { kind: 'error'; message: string }

export const CLI_USAGE = `Usage: highnet-tui [options]

Start the HighNet node console, or use one of these options:
  -h, --help       Show this help and exit
  --version        Show the installed TUI version and exit
`

export function formatVersion(version: string): string {
  return `HighNetTUI ${version}`
}

export function parseCliArgs(args: string[]): CliRequest {
  const options = args.filter((arg) => arg.startsWith('-'))
  if (args.length === 0) return { kind: 'run' }
  if (args.length === 1 && (args[0] === '-h' || args[0] === '--help')) return { kind: 'help' }
  if (args.length === 1 && args[0] === '--version') return { kind: 'version' }
  if (options.length === 0) return { kind: 'error', message: `Unexpected positional arguments: ${args.join(' ')}` }
  return { kind: 'error', message: `Unknown or conflicting option${options.length > 1 ? 's' : ''}: ${options.join(' ')}` }
}
