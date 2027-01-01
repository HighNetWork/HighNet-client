import { Card, CardContent, CardHeader } from './ui/card'
import { useI18n } from '../i18n'

export function ResourceSetupSkeleton() {
  const { t } = useI18n()
  return (
    <div aria-label={t('Загрузка настроек узла')} aria-busy="true" className="space-y-3">
      <div className="mb-4 space-y-2">
        <div className="h-5 w-44 animate-pulse rounded bg-white/[0.08]" />
        <div className="h-3 w-3/4 animate-pulse rounded bg-white/[0.06]" />
      </div>
      {[0, 1, 2].map((item) => (
        <Card key={item} aria-hidden="true" className="border-white/[0.075] bg-card/85">
          <CardHeader className="flex-row items-center justify-between space-y-0 p-4 pb-2">
            <div className="space-y-2">
              <div className="h-4 w-36 animate-pulse rounded bg-white/[0.09]" />
              <div className="h-3 w-20 animate-pulse rounded bg-white/[0.06]" />
            </div>
            <div className="h-6 w-14 animate-pulse rounded bg-white/[0.08]" />
          </CardHeader>
          <CardContent className="p-4 pt-3">
            <div className="h-2 animate-pulse rounded-full bg-primary/30" />
          </CardContent>
        </Card>
      ))}
      <Card aria-hidden="true" className="border-white/[0.075] bg-card/85">
        <CardContent className="flex items-center gap-3 p-4">
          <div className="h-6 w-11 animate-pulse rounded-full bg-white/[0.09]" />
          <div className="h-3 w-2/3 animate-pulse rounded bg-white/[0.06]" />
        </CardContent>
      </Card>
      <div className="h-11 w-full animate-pulse rounded-md bg-primary/25" />
    </div>
  )
}
