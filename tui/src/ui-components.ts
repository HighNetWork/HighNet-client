import {
  BoxRenderable,
  StyledText,
  TextRenderable,
  bg,
  bold,
  fg,
  type CliRenderer,
  type TextChunk,
} from '@opentui/core'
import { localizeTui, type UiLanguage } from './i18n'
import type { ViewControl, ViewLogEntry, ViewProgress, ViewStep, ViewTab, ViewTone } from './view'

const TONE_COLOR: Record<ViewTone, string> = {
  border: '#34445a', title: '#7dd3fc', section: '#a5b4fc', selected: '#f8fafc',
  success: '#86efac', warning: '#fcd34d', error: '#fca5a5', muted: '#cbd5e1',
  normal: '#e2e8f0', action: '#67e8f9',
}

export function createToneText(renderer: CliRenderer, text: string, tone: ViewTone, language: UiLanguage, width: number | `${number}%` | 'auto' = '100%') {
  let chunk: TextChunk = fg(TONE_COLOR[tone])(localizeTui(text, language))
  if (tone === 'title' || tone === 'section' || tone === 'selected') chunk = bold(chunk)
  return new TextRenderable(renderer, { width, height: 'auto', wrapMode: 'word', fg: TONE_COLOR[tone], content: new StyledText([chunk]) })
}

export function createBadge(renderer: CliRenderer, label: string, tone: ViewTone, language: UiLanguage) {
  const color = TONE_COLOR[tone]
  return new TextRenderable(renderer, {
    width: 'auto', height: 1, fg: color,
    content: new StyledText([bg('#18212d')(bold(fg(color)(` ${localizeTui(label, language)} `)))]),
  })
}

export function createRangeControl(renderer: CliRenderer, control: Extract<ViewControl, { kind: 'range' }>, language: UiLanguage, onActivate?: (controlId: string) => void) {
  const color = control.disabled ? '#64748b' : control.selected ? '#22d3ee' : '#cbd5e1'
  const trackColor = control.disabled ? '#64748b' : '#67e8f9'
  const range = Math.max(0, control.max - control.min)
  const ratio = range === 0 ? 0 : Math.max(0, Math.min(1, (control.value - control.min) / range))
  const filled = Math.round(ratio * 16)
  const root = new BoxRenderable(renderer, {
    width: '100%', flexDirection: 'column', gap: 0, paddingX: 1, paddingY: 0,
    border: ['left'], borderColor: control.selected ? '#22d3ee' : '#263447',
    backgroundColor: '#0d141e',
    onMouseDown: (event) => {
      if (event.button === 0 && !control.disabled && control.controlId) {
        event.stopPropagation()
        onActivate?.(control.controlId)
      }
    },
  })
  const label = control.selected ? `› ${localizeTui(control.label, language)}` : `  ${localizeTui(control.label, language)}`
  root.add(new TextRenderable(renderer, {
    width: '100%', height: 1, fg: color,
    content: new StyledText([bold(fg(color)(label)), fg('#e2e8f0')(`   ${control.value}${control.unit ? ` ${control.unit}` : ''}`),
      ...(control.selected && !control.disabled ? [fg('#67e8f9')('   ← / →')] : [])]),
  }))
  root.add(new TextRenderable(renderer, {
    width: '100%', height: 1, fg: trackColor,
    content: new StyledText([
      fg(trackColor)(`  ${'━'.repeat(filled)}${'─'.repeat(16 - filled)}`),
      fg('#64748b')(`  ${control.min} — ${control.max}${control.unit ? ` ${control.unit}` : ''}`),
    ]),
  }))
  return root
}

export function createToggleControl(renderer: CliRenderer, control: Extract<ViewControl, { kind: 'toggle' }>, language: UiLanguage, onActivate?: (controlId: string) => void) {
  const stateTone: ViewTone = control.disabled ? 'muted' : control.checked ? 'success' : 'muted'
  const stateColor = TONE_COLOR[stateTone]
  const root = new BoxRenderable(renderer, {
    width: '100%', flexDirection: 'column', gap: 0, paddingX: 1, paddingY: 0,
    border: ['left'], borderColor: control.selected ? '#22d3ee' : '#263447',
    backgroundColor: '#0d141e',
    onMouseDown: (event) => {
      if (event.button === 0 && !control.disabled && control.controlId) {
        event.stopPropagation()
        onActivate?.(control.controlId)
      }
    },
  })
  const label = control.selected ? `› ${localizeTui(control.label, language)}` : `  ${localizeTui(control.label, language)}`
  root.add(new TextRenderable(renderer, {
    width: '100%', height: 1, fg: '#e2e8f0',
    content: new StyledText([
      bold(fg(control.selected ? '#22d3ee' : '#e2e8f0')(label)),
      bg('#18212d')(bold(fg(stateColor)(control.checked ? '  [ ● ON ]  ' : '  [ ○ OFF ]  '))),
      ...(control.selected && !control.disabled ? [fg('#94a3b8')('Enter to toggle')] : []),
    ]),
  }))
  if (control.description) root.add(createToneText(renderer, control.description, 'muted', language))
  return root
}

export function createActionControl(
  renderer: CliRenderer,
  control: Extract<ViewControl, { kind: 'action' }>,
  language: UiLanguage,
  onActivate?: (controlId: string) => void,
) {
  const tone = control.disabled ? 'muted' : control.tone ?? (control.selected ? 'selected' : 'action')
  const color = TONE_COLOR[tone]
  return new TextRenderable(renderer, {
    width: 'auto', height: 1, fg: color,
    onMouseDown: (event) => {
      if (event.button === 0 && !control.disabled && control.controlId) {
        event.stopPropagation()
        onActivate?.(control.controlId)
      }
    },
    content: new StyledText([
      bg(control.selected ? '#12303a' : '#18212d')(bold(fg(color)(control.selected ? `  › ${localizeTui(control.label, language)}  ` : `  ${localizeTui(control.label, language)}  `))),
      ...(control.hint ? [fg('#94a3b8')(`  ${control.hint}`)] : control.selected ? [fg('#94a3b8')('  Enter')] : []),
    ]),
  })
}

export function createTabs(renderer: CliRenderer, tabs: ViewTab[], language: UiLanguage, onActivate?: (tabKey: string) => void) {
  const root = new BoxRenderable(renderer, {
    width: '100%', flexDirection: 'row', gap: 1, paddingX: 1,
    border: ['bottom'], borderColor: '#263447',
  })
  for (const tab of tabs) {
    const color = tab.selected ? '#67e8f9' : '#94a3b8'
    const label = ` ${localizeTui(tab.label, language)}  ${tab.key} `
    root.add(new TextRenderable(renderer, {
      width: 'auto', height: 1, fg: color,
      onMouseDown: (event) => {
        if (event.button === 0) {
          event.stopPropagation()
          onActivate?.(tab.key)
        }
      },
      content: new StyledText([tab.selected ? bg('#12303a')(bold(fg(color)(label))) : fg(color)(label)]),
    }))
  }
  return root
}

export function createProgressSteps(renderer: CliRenderer, steps: ViewStep[], language: UiLanguage) {
  return createStepsBox(renderer, steps, language)
}

export function createProgressBar(renderer: CliRenderer, progress: ViewProgress, language: UiLanguage) {
  const total = Math.max(1, progress.total)
  const value = Math.max(0, Math.min(total, progress.value))
  const ratio = value / total
  const filled = Math.round(ratio * 30)
  const spinner = ['◐', '◓', '◑', '◒'][Math.floor(Date.now() / 120) % 4]
  const root = new BoxRenderable(renderer, {
    width: '100%', flexDirection: 'column', gap: 0, paddingX: 1,
    border: ['left'], borderColor: '#22d3ee', backgroundColor: '#0d141e',
  })
  const title = `${progress.active ? `${spinner} ` : '✓ '}${localizeTui(progress.label, language)}`
  const pct = Math.round(ratio * 100)
  root.add(new TextRenderable(renderer, {
    width: '100%', height: 1, fg: '#e2e8f0',
    content: new StyledText([
      bold(fg(progress.active ? '#67e8f9' : '#86efac')(title)),
      fg('#94a3b8')(`  ${value}/${total} ${localizeTui('stages', language)}`),
      fg('#e2e8f0')(`  ${pct}%`),
    ]),
  }))
  root.add(new TextRenderable(renderer, {
    width: '100%', height: 1, fg: '#22d3ee',
    content: new StyledText([
      fg('#67e8f9')(`  ${'━'.repeat(filled)}`),
      fg('#334155')('─'.repeat(30 - filled)),
    ]),
  }))
  return root
}

function createStepsBox(renderer: CliRenderer, steps: ViewStep[], language: UiLanguage) {
  const root = new BoxRenderable(renderer, { width: '100%', flexDirection: 'column', gap: 1 })
  const symbols = { complete: '✓', active: '●', pending: '○', error: '!' }
  const tones: Record<typeof steps[number]['state'], string> = {
    complete: '#4ade80', active: '#22d3ee', pending: '#64748b', error: '#fb7185',
  }
  steps.forEach((step, index) => {
    const item = new BoxRenderable(renderer, {
      width: '100%', flexDirection: 'column', gap: 0, paddingX: 1,
      border: ['left'], borderColor: tones[step.state], backgroundColor: '#0d141e',
    })
    const heading = new BoxRenderable(renderer, { width: '100%', flexDirection: 'row', gap: 1 })
    heading.add(new TextRenderable(renderer, { width: 3, height: 1, fg: tones[step.state], content: new StyledText([bold(fg(tones[step.state])(`${index + 1} ${symbols[step.state]}`))]) }))
    heading.add(createToneText(renderer, step.label, step.state === 'active' ? 'selected' : step.state === 'error' ? 'error' : step.state === 'complete' ? 'success' : 'muted', language, 'auto'))
    item.add(heading)
    item.add(createToneText(renderer, step.detail, step.state === 'active' ? 'normal' : 'muted', language))
    root.add(item)
  })
  return root
}

export function createDataTable(renderer: CliRenderer, headers: string[], rows: string[][], tones: ViewTone[] = [], width = 100, language: UiLanguage) {
  const root = new BoxRenderable(renderer, { width: '100%', flexDirection: 'column', gap: 0 })
  if (!headers.length) return root
  const tableWidth = Math.max(headers.length * 4, Math.floor(width) - 8)
  const columnWidths = headers.map((header, index) => {
    const longest = Math.max(header.length, ...rows.map((row) => (row[index] ?? '').length))
    return Math.max(4, Math.min(24, longest, Math.floor((tableWidth - 3 * (headers.length - 1)) / headers.length)))
  })
  const renderRow = (values: string[], tone: ViewTone) => {
    const text = values.map((value, index) => {
      const limit = columnWidths[index]!
      const clipped = value.length > limit ? `${value.slice(0, Math.max(1, limit - 1))}…` : value
      return clipped.padEnd(limit)
    }).join(' │ ')
    root.add(createToneText(renderer, text, tone, language))
  }
  renderRow(headers, 'section')
  renderRow(columnWidths.map((size) => '─'.repeat(size)), 'border')
  rows.forEach((row, index) => renderRow(row, tones[index] ?? 'normal'))
  return root
}

const LOG_TONES: Record<ViewLogEntry['level'], ViewTone> = {
  debug: 'muted', info: 'normal', success: 'success', warning: 'warning', error: 'error',
}

export function classifyLogLine(source: string): ViewLogEntry {
  const text = source.replace(/[\r\n\t]/g, ' ').trim()
  const match = text.match(/^(\S+\s+\S+)\s+\[(DEBUG|INFO|SUCCESS|WARN(?:ING)?|ERROR|FATAL)\]\s*(.*)$/i)
  const rawLevel = match?.[2]?.toLowerCase()
  const level: ViewLogEntry['level'] = rawLevel === 'fatal' || rawLevel === 'error' ? 'error'
    : rawLevel?.startsWith('warn') ? 'warning'
      : rawLevel === 'success' ? 'success'
        : rawLevel === 'debug' ? 'debug' : 'info'
  if (match) return { time: match[1], level, message: match[3] || '' }
  const inferred = /\b(fatal|error|exception|fail(?:ed|ure)?)\b/i.test(text) ? 'error'
    : /\b(warn|warning|retry)\b/i.test(text) ? 'warning'
      : /\b(ready|success|started|connected)\b/i.test(text) ? 'success' : 'info'
  return { level: inferred, message: text }
}

export function createLogViewer(renderer: CliRenderer, entries: ViewLogEntry[], language: UiLanguage) {
  const root = new BoxRenderable(renderer, { width: '100%', flexDirection: 'column', gap: 0 })
  for (const entry of entries) {
    const tone = LOG_TONES[entry.level]
    const label = entry.level.toUpperCase().padEnd(7)
    const timestamp = entry.time ? `${entry.time} ` : ''
    const message = new TextRenderable(renderer, {
      width: '100%', height: 'auto', wrapMode: 'word', fg: TONE_COLOR[tone],
      content: new StyledText([fg('#64748b')(timestamp), bg('#18212d')(bold(fg(TONE_COLOR[tone])(` ${label} `))), fg(TONE_COLOR[tone])(` ${localizeTui(entry.message, language)}`)]),
    })
    root.add(message)
  }
  return root
}
