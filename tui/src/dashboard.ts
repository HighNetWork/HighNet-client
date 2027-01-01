import {
  BoxRenderable,
  ScrollBoxRenderable,
  StyledText,
  TextRenderable,
  ImageRenderable,
  NativeImage,
  bg,
  bold,
  fg,
  type CliRenderer,
  type TextChunk,
} from '@opentui/core'
import { localizeTui, type UiLanguage } from './i18n'
import type { ViewCard, ViewLine, ViewTone } from './view'
import { createQrMatrix, createQrRgba } from './qr'
import { createActionControl, createBadge, createDataTable, createLogViewer, createProgressBar, createProgressSteps, createRangeControl, createTabs, createToggleControl } from './ui-components'

const COLORS: Record<ViewTone, string> = {
  border: '#34445a', title: '#7dd3fc', section: '#a5b4fc', selected: '#f8fafc',
  success: '#86efac', warning: '#fcd34d', error: '#fca5a5', muted: '#cbd5e1',
  normal: '#e2e8f0', action: '#67e8f9',
}

const CARD_BG = '#101722'

function wrappedLineCount(text: string, width: number, maxLines: number) {
  let lines = 1
  let used = 0
  for (const word of text.split(/\s+/)) {
    const size = [...word].length
    if (used && used + 1 + size > width) {
      lines += 1
      used = size
    } else {
      used += (used ? 1 : 0) + size
    }
  }
  return Math.max(1, Math.min(maxLines, lines))
}

export function arrangeCards(cards: ViewCard[], width: number, title: string) {
  if (width < 104 || cards.length < 2 || title.startsWith('VM LOGS')) return cards.map((card) => [card])
  const rows: ViewCard[][] = []
  let pending: ViewCard[] = []
  for (const card of cards) {
    if (card.qrValue) {
      if (pending.length) rows.push(pending)
      pending = []
      rows.push([card])
      continue
    }
    pending.push(card)
    if (pending.length === 2) {
      rows.push(pending)
      pending = []
    }
  }
  if (pending.length) rows.push(pending)
  return rows
}

function styled(line: ViewLine, language: UiLanguage) {
  const text = localizeTui(line.text, language)
  let chunk: TextChunk = fg(COLORS[line.tone])(text)
  if (line.tone === 'title' || line.tone === 'section' || line.tone === 'selected') chunk = bold(chunk)
  return new StyledText([chunk])
}

export class Dashboard {
  readonly root: BoxRenderable
  private readonly renderer: CliRenderer
  private readonly header: TextRenderable
  private readonly body: ScrollBoxRenderable
  private readonly footer: BoxRenderable
  private readonly footerText: TextRenderable
  private lastTitle = ''
  private lastSnapshot = ''
  private language: UiLanguage = 'en'
  private readonly onAction: (actionId: string) => void

  constructor(renderer: CliRenderer, onAction: (actionId: string) => void = () => {}) {
    this.renderer = renderer
    this.onAction = onAction
    this.root = new BoxRenderable(renderer, {
      id: 'highnet-app', width: '100%', height: '100%', flexDirection: 'column',
      paddingX: 1, backgroundColor: '#0b0d12',
    })
    this.header = new TextRenderable(renderer, {
      id: 'highnet-header', width: '100%', height: 2, fg: '#7dd3fc',
    })
    this.body = new ScrollBoxRenderable(renderer, {
      id: 'highnet-content', width: '100%', flexGrow: 1, minHeight: 0,
      flexDirection: 'column', gap: 1, paddingTop: 1, paddingBottom: 1,
      // Paint the whole viewport on every screen change. Transparent cells
      // in a shorter page can otherwise leave terminal-specific stale glyphs.
      backgroundColor: '#0b0d12',
      scrollY: true, scrollX: false, viewportCulling: true,
      verticalScrollbarOptions: {
        trackOptions: { foregroundColor: '#34445a', backgroundColor: '#101722' },
      },
    })
    this.footer = new BoxRenderable(renderer, {
      id: 'highnet-footer', width: '100%', height: 2, minHeight: 2, flexShrink: 0,
      border: ['top'], borderColor: '#263447',
    })
    this.footerText = new TextRenderable(renderer, {
      id: 'highnet-key-hints', width: '100%', height: 1, wrapMode: 'word', fg: '#67e8f9',
    })
    this.footer.add(this.footerText)
    this.root.add(this.header)
    this.root.add(this.body)
    this.root.add(this.footer)
    renderer.root.add(this.root)
  }

  update(input: { title: string; cards: ViewCard[]; footer: string; language: UiLanguage; width: number; revealCard?: string }) {
    const snapshot = JSON.stringify(input)
    if (snapshot === this.lastSnapshot) return
    this.lastSnapshot = snapshot
    const sameScreen = input.title === this.lastTitle
    const wasAtBottom = this.body.scrollTop + this.body.viewport.height >= this.body.scrollHeight - 1
    const previousOffset = sameScreen ? this.body.scrollTop : 0
    const followLogs = input.title.startsWith('VM LOGS') && (!sameScreen || wasAtBottom)
    this.lastTitle = input.title
    this.language = input.language

    if (!sameScreen) {
      // Reset both axes before removing the old page, not only after the new
      // layout. This prevents a transient frame from exposing old scrolled
      // content while the next page is being measured.
      this.body.scrollTop = 0
      this.body.scrollLeft = 0
    }

    this.header.content = new StyledText([
      bold(fg('#7dd3fc')(` HIGHNET  /  ${localizeTui(input.title, input.language)}`)),
    ])
    this.footerText.content = styled({ text: input.footer, tone: 'action' }, input.language)
    const footerLines = wrappedLineCount(input.footer, Math.max(24, input.width - 4), 3)
    this.footer.height = footerLines + 1
    this.footerText.height = footerLines

    for (const child of [...this.body.getChildren()]) {
      this.body.remove(child)
      child.destroyRecursively()
    }
    for (const row of arrangeCards(input.cards, input.width, input.title)) {
      if (row.length === 1) {
        const card = row[0]!
        if (card.variant === 'dialog') {
          const centered = new BoxRenderable(this.renderer, {
            width: '100%', flexGrow: 1, flexDirection: 'row',
            alignItems: 'center', justifyContent: 'center',
          })
          centered.add(this.makeCard(card, '72%'))
          this.body.add(centered)
        } else {
          this.body.add(this.makeCard(card, '100%'))
        }
        continue
      }
      const cardRow = new BoxRenderable(this.renderer, {
        width: '100%', flexDirection: 'row', alignItems: 'stretch', gap: 1,
      })
      for (const card of row) cardRow.add(this.makeCard(card, '49%'))
      this.body.add(cardRow)
    }
    this.body.afterLayout(() => {
      this.scrollTo(followLogs ? Number.POSITIVE_INFINITY : previousOffset)
      if (input.revealCard) this.scrollCardIntoView(input.revealCard)
      this.renderer.requestRender()
    })
  }

  scrollCardIntoView(title: string) {
    const id = this.cardId(title)
    const child = this.body.getRenderable(id)
    if (!child) return

    let childTop = child.getComputedLayout().top
    let parent = child.parent
    while (parent && parent !== this.body) {
      childTop += parent.getComputedLayout().top
      parent = parent.parent
    }
    if (parent !== this.body) return

    const currentTop = this.body.scrollTop
    const viewportHeight = this.body.viewport.height
    const inset = Math.min(1, Math.floor(viewportHeight / 4))
    let delta = 0
    if (childTop - inset < currentTop) {
      delta = childTop - inset - currentTop
    } else if (childTop + child.getComputedLayout().height + inset > currentTop + viewportHeight) {
      delta = childTop + child.getComputedLayout().height + inset - currentTop - viewportHeight
    }
    if (delta !== 0) this.body.scrollBy(delta, 'absolute')
  }

  scrollBy(delta: number) {
    this.body.scrollBy(delta, 'step')
  }

  scrollTo(position: number) {
    // OpenTUI's native absolute-scroll call can return status -1 at the exact
    // maximum offset, even when the offset was computed from its layout. A
    // relative scroll request is safely clamped by the native scroll viewport.
    if (position === Number.POSITIVE_INFINITY) {
      this.body.scrollBy(Number.MAX_SAFE_INTEGER, 'step')
      return
    }
    const maximum = Math.max(0, this.body.scrollHeight - this.body.viewport.height)
    const target = Number.isFinite(position)
      ? Math.max(0, Math.min(maximum, position))
      : position > 0 ? maximum : 0
    this.body.scrollTo(target)
  }

  private makeCard(card: ViewCard, width: number | `${number}%`) {
    const accent = card.variant === 'alert'
      ? card.rows.some((line) => line.tone === 'error') ? '#fb7185' : '#fbbf24'
      : card.rows.some((line) => line.tone === 'selected') || card.controls?.some((control) => control.selected)
      ? '#22d3ee'
      : card.badges?.some((badge) => badge.tone === 'error')
        ? '#fb7185'
        : card.badges?.some((badge) => badge.tone === 'warning')
          ? '#fbbf24'
      : card.rows.some((line) => line.tone === 'warning')
        ? '#fbbf24'
        : card.rows.some((line) => line.tone === 'error')
          ? '#fb7185'
          : card.rows.some((line) => line.tone === 'success')
            ? '#4ade80'
            : '#34445a'
    const box = new BoxRenderable(this.renderer, {
      id: this.cardId(card.title),
      width, flexDirection: 'column', gap: 0, paddingX: 1, paddingY: 1,
      border: true, borderStyle: 'rounded', borderColor: accent,
      backgroundColor: CARD_BG, title: ` ${localizeTui(card.title, this.language)} `,
      titleColor: accent === '#34445a' ? '#a5b4fc' : accent,
    })
    for (const line of card.rows) {
      box.add(new TextRenderable(this.renderer, {
        width: '100%', height: 'auto', wrapMode: 'word', fg: COLORS[line.tone],
        content: styled(line, this.language),
      }))
    }
    if (card.badges?.length) {
      const badgeRow = new BoxRenderable(this.renderer, { width: '100%', flexDirection: 'row', gap: 1 })
      for (const badge of card.badges) badgeRow.add(createBadge(this.renderer, badge.label, badge.tone, this.language))
      box.add(badgeRow)
    }
    for (const control of card.controls ?? []) {
      if (control.kind === 'range') box.add(createRangeControl(this.renderer, control, this.language, this.onAction))
      else if (control.kind === 'toggle') box.add(createToggleControl(this.renderer, control, this.language, this.onAction))
      else box.add(createActionControl(this.renderer, control, this.language, this.onAction))
    }
    if (card.tabs?.length) box.add(createTabs(this.renderer, card.tabs, this.language, (key) => this.onAction(`tab:${key}`)))
    if (card.progress) box.add(createProgressBar(this.renderer, card.progress, this.language))
    if (card.steps?.length) box.add(createProgressSteps(this.renderer, card.steps, this.language))
    if (card.logs?.length) box.add(createLogViewer(this.renderer, card.logs, this.language))
    if (card.table) {
      const requestedWidth = typeof width === 'number'
        ? width
        : this.renderer.width * Number.parseFloat(width) / 100
      box.add(createDataTable(this.renderer, card.table.headers, card.table.rows, card.table.tones, requestedWidth, this.language))
    }
    if (card.qrValue) {
      const matrix = createQrMatrix(card.qrValue)
      const capabilities = this.renderer.capabilities
      const supportsRasterImages = !!(capabilities?.kitty_graphics || capabilities?.sixel)
      if (supportsRasterImages) {
        const image = NativeImage.fromRgba(createQrRgba(card.qrValue, 300), 300, 300)
        box.add(new ImageRenderable(this.renderer, {
          source: image, width: 38, height: 19, fit: 'fill', protocol: 'auto',
        }))
      } else {
      for (let row = 0; row < matrix.length; row += 2) {
        const chunks: TextChunk[] = []
        let run = ''
        let previous = ''
        const flush = () => {
          if (!run) return
          const [glyph, foreground, background] = previous.split('|')
          chunks.push(bg(background!)(fg(foreground!)(run)))
          run = ''
        }
        for (let col = 0; col < matrix.length; col += 1) {
          const top = matrix[row]![col]!
          const bottom = matrix[row + 1]?.[col] ?? false
          const glyph = top ? bottom ? '█' : '▀' : bottom ? '▄' : ' '
          const foreground = top ? '#111318' : '#ffffff'
          const background = bottom ? '#111318' : '#ffffff'
          const style = `${glyph}|${foreground}|${background}`
          if (style !== previous) flush()
          previous = style
          run += glyph
        }
        flush()
        box.add(new TextRenderable(this.renderer, {
          width: '100%', height: 1, content: new StyledText(chunks),
        }))
      }
      }
      if (card.qrLink) {
        box.add(new TextRenderable(this.renderer, {
          width: '100%', height: 'auto', wrapMode: 'word', fg: COLORS.action,
          content: styled({ text: card.qrLink, tone: 'action' }, this.language),
        }))
      }
    }
    return box
  }

  private cardId(title: string) {
    return `highnet-card-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`
  }
}
