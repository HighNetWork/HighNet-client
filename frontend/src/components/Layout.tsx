import { useState, type ReactNode } from 'react'
import { Check, ChevronDown, Languages } from 'lucide-react'
import { languages, useI18n } from '../i18n'

interface LayoutProps {
  children: ReactNode
  title: string
  description: string
}

export function Layout({ children, title, description }: LayoutProps) {
  const { language, setLanguage, t } = useI18n()
  const [languageMenuOpen, setLanguageMenuOpen] = useState(false)
  const currentLanguage = languages.find((item) => item.code === language) ?? languages[0]
  return (
    <main className="relative z-10 container mx-auto w-full max-w-5xl px-4 pb-8 pt-4 sm:px-7 sm:pt-6">
      <div className="mb-4 flex items-start justify-between gap-3">
      <section className="space-y-1.5" aria-labelledby="page-title">
        <h1 id="page-title" className="text-[22px] font-semibold leading-tight tracking-[-.035em] sm:text-2xl">
          {t(title)}
        </h1>
        <p className="max-w-xl text-xs leading-relaxed text-muted-foreground sm:text-sm">
          {t(description)}
        </p>
      </section>
      <div className="relative shrink-0">
        <button
          type="button"
          aria-label={t('Выберите язык')}
          aria-expanded={languageMenuOpen}
          onClick={() => setLanguageMenuOpen((open) => !open)}
          className="inline-flex h-9 items-center gap-2 rounded-lg border border-white/10 bg-card/80 px-3 text-xs font-medium text-foreground transition hover:bg-white/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Languages size={15} className="text-primary" />
          <span>{currentLanguage.flag}</span>
          <span className="hidden sm:inline">{currentLanguage.name}</span>
          <ChevronDown size={13} className="text-muted-foreground" />
        </button>
        {languageMenuOpen && (
          <>
            <button aria-label="Close language menu" className="fixed inset-0 z-20 cursor-default" onClick={() => setLanguageMenuOpen(false)} />
            <div role="menu" aria-label={t('Выберите язык')} className="absolute right-0 z-30 mt-2 w-48 overflow-hidden rounded-xl border border-white/10 bg-[#211e27] p-1.5 shadow-2xl">
              <button
                role="menuitemradio"
                aria-checked={false}
                onClick={() => { setLanguage('auto'); setLanguageMenuOpen(false) }}
                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs text-muted-foreground hover:bg-white/[0.07] hover:text-foreground"
              >
                <span className="w-5 text-center">🌐</span><span className="flex-1">{t('Авто')}</span>
              </button>
              <div className="my-1 border-t border-white/[0.08]" />
              {languages.map((item) => (
                <button
                  key={item.code}
                  role="menuitemradio"
                  aria-checked={language === item.code}
                  onClick={() => { setLanguage(item.code); setLanguageMenuOpen(false) }}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs hover:bg-white/[0.07]"
                >
                  <span className="w-5 text-center">{item.flag}</span><span className="flex-1">{item.name}</span>
                  {language === item.code && <Check size={14} className="text-primary" />}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      </div>
      {children}
    </main>
  )
}
