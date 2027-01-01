export type ViewTone = 'border' | 'title' | 'section' | 'selected' | 'success' | 'warning' | 'error' | 'muted' | 'normal' | 'action'

export type ViewLine = { text: string; tone: ViewTone }
export type ViewLogEntry = { time?: string; level: 'debug' | 'info' | 'success' | 'warning' | 'error'; message: string }
export type ViewControl =
  | { kind: 'range'; label: string; value: number; min: number; max: number; unit: string; selected: boolean; disabled?: boolean; controlId?: string }
  | { kind: 'toggle'; label: string; checked: boolean; selected: boolean; disabled?: boolean; description?: string; controlId?: string }
  | { kind: 'action'; label: string; selected: boolean; disabled?: boolean; tone?: ViewTone; controlId?: string; hint?: string }
export type ViewTab = { label: string; key: string; selected: boolean }
export type ViewBadge = { label: string; tone: ViewTone }
export type ViewStep = { label: string; detail: string; state: 'complete' | 'active' | 'pending' | 'error' }
export type ViewProgress = { value: number; total: number; label: string; active?: boolean }
export type ViewCard = {
  title: string
  rows: ViewLine[]
  qrValue?: string
  qrLink?: string
  variant?: 'dialog' | 'alert'
  table?: { headers: string[]; rows: string[][]; tones?: ViewTone[] }
  controls?: ViewControl[]
  tabs?: ViewTab[]
  badges?: ViewBadge[]
  logs?: ViewLogEntry[]
  steps?: ViewStep[]
  progress?: ViewProgress
}

export function wrapViewRows(width: number, rows: ViewLine[]): ViewLine[] {
  const frameWidth = Math.max(36, Math.min(100, Math.floor(width)))
  const contentWidth = frameWidth - 4
  const wrapped: ViewLine[] = []
  for (const line of rows) {
    const text = line.text.replace(/[\r\n\t]/g, ' ')
    if (!text) {
      wrapped.push(line)
      continue
    }
    let remaining = text
    while (remaining.length > contentWidth) {
      let cut = remaining.lastIndexOf(' ', contentWidth)
      if (cut < Math.floor(contentWidth * 0.55)) cut = contentWidth
      wrapped.push({ text: remaining.slice(0, cut).trimEnd(), tone: line.tone })
      remaining = remaining.slice(cut).trimStart()
    }
    wrapped.push({ text: remaining, tone: line.tone })
  }
  return wrapped
}

export function dashboardFrame(width: number, title: string, rows: ViewLine[]): ViewLine[] {
  const frameWidth = Math.max(36, Math.min(100, Math.floor(width)))
  const contentWidth = frameWidth - 4
  const fit = (value: string) => value.length <= contentWidth ? value.padEnd(contentWidth) : `${value.slice(0, contentWidth - 1)}…`
  const border = (left: string, middle: string, right: string): ViewLine => ({
    text: `${left}${middle.repeat(frameWidth - 2)}${right}`,
    tone: 'border',
  })
  const row = (line: ViewLine): ViewLine => ({
    text: `│ ${fit(line.text)} │`,
    tone: line.tone,
  })

  return [
    border('╭', '─', '╮'),
    row({ text: `HIGHNET  /  ${title}`, tone: 'title' }),
    border('├', '─', '┤'),
    ...wrapViewRows(frameWidth, rows).map(row),
    border('╰', '─', '╯'),
  ]
}

export function cardLines(width: number, title: string, rows: ViewLine[]): ViewLine[] {
  const frameWidth = Math.max(36, Math.min(100, Math.floor(width)))
  const innerWidth = frameWidth - 4
  const left = '╭─ '
  const titleText = title.toUpperCase().slice(0, innerWidth)
  const top = `${left}${titleText.padEnd(innerWidth, '─')}╮`
  const content = wrapViewRows(frameWidth, rows).map((line): ViewLine => ({
    text: `│ ${line.text.padEnd(innerWidth).slice(0, innerWidth)} │`,
    tone: line.tone,
  }))
  return [
    { text: top, tone: 'border' },
    ...content,
    { text: `╰${'─'.repeat(frameWidth - 2)}╯`, tone: 'border' },
  ]
}
