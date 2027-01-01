import { useEffect, useState, useRef } from 'react'
import { CheckCircle2, CircleAlert, LoaderCircle, Terminal } from 'lucide-react'
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card'
import { Button } from '../components/ui/button'
import { fetchStatus, fetchDeviceStatus, notifyVmReady } from '../api'
import { useI18n } from '../i18n'

const VM_START_TIMEOUT_SEC = 300
function showReadyNotification(message: string) {
  if (typeof window === 'undefined' || !window.Notification) return
  if (Notification.permission === 'granted') {
    try {
      new Notification('HighNet', { body: message })
    } catch {
      // ignore
    }
  }
}

async function requestNotificationPermission() {
  if (typeof window === 'undefined' || !window.Notification) return
  if (Notification.permission === 'default') {
    try {
      await Notification.requestPermission()
    } catch {
      // ignore
    }
  }
}

type Phase = 'launch' | 'ip'

interface LoadingScreenProps {
  onDone: () => void
  onFailed?: () => void
  pollIntervalMs?: number
}

export function LoadingScreen({ onDone, onFailed, pollIntervalMs = 800 }: LoadingScreenProps) {
  const { t } = useI18n()
  const [log, setLog] = useState<string[]>([])
  const [lastLine, setLastLine] = useState(t('Запуск...'))
  const [phase, setPhase] = useState<Phase>('launch')
  const [countdown, setCountdown] = useState(VM_START_TIMEOUT_SEC)
  const [failure, setFailure] = useState<string | null>(null)
  const hasSucceeded = useRef(false)
  const timeoutFired = useRef(false)
  const localizeLaunchLine = (line: string) => {
    const diskErrorPrefix = '✗ Диск: '
    const qemuPidPrefix = '✓ QEMU запущен  PID='
    if (line.startsWith(diskErrorPrefix)) {
      return `${t('Ошибка диска')}: ${line.slice(diskErrorPrefix.length)}`
    }
    if (line.startsWith(qemuPidPrefix)) {
      return `${t('✓ QEMU запущен')}  PID=${line.slice(qemuPidPrefix.length)}`
    }
    const gpuReadyPrefix = '✓ RPC-сервер GPU запущен ('
    if (line.startsWith(gpuReadyPrefix)) {
      const suffix = line.slice(gpuReadyPrefix.length)
      const splitAt = suffix.indexOf('): ')
      if (splitAt >= 0) {
        return `${t('✓ RPC-сервер GPU запущен')} (${suffix.slice(0, splitAt)}): ${suffix.slice(splitAt + 3)}`
      }
    }
    const gpuErrorPrefix = '✗ Шеринг GPU: '
    if (line.startsWith(gpuErrorPrefix)) {
      return `${t('✗ Шеринг GPU: ')}${line.slice(gpuErrorPrefix.length)}`
    }
    const networkErrorPrefix = '✗ Авторизация HighNet: '
    if (line.startsWith(networkErrorPrefix)) {
      return `${t(networkErrorPrefix)}${line.slice(networkErrorPrefix.length)}`
    }
    return t(line)
  }

  useEffect(() => { requestNotificationPermission() }, [])

  useEffect(() => {
    if (phase !== 'launch' || failure) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (cancelled) return
      try {
        const status = await fetchStatus()
        if (cancelled) return
        setLog(status.log || [])
        if (status.log?.length) setLastLine(status.log[status.log.length - 1] ?? '')
        if (status.launch_done) {
          if (status.running) {
             setLastLine(t('Ожидаем готовность VM...'))
            setPhase('ip')
          } else {
            const errorLine = [...(status.log || [])].reverse().find((line) => line.startsWith('✗'))
            setFailure(errorLine || t('VM остановилась до завершения запуска.'))
          }
          return
        }
      } catch {
        // Continue polling while the local VM launcher is responding.
      }
      if (!cancelled) timer = setTimeout(tick, pollIntervalMs)
    }
    tick()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [phase, failure, pollIntervalMs, t])

  useEffect(() => {
    if (phase !== 'ip' || failure) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (cancelled) return
      try {
        const device = await fetchDeviceStatus()
        if (cancelled) return
        if (device?.available) {
          hasSucceeded.current = true
          notifyVmReady('HighNet', t('VM запущена и готова к работе.')).catch(() => {})
          showReadyNotification(t('VM запущена и готова к работе.'))
          onDone()
          return
        }
      } catch {
        // The VM may still be starting its service.
      }
      if (!cancelled) timer = setTimeout(tick, 2000)
    }
    tick()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [phase, failure, onDone, t])

  useEffect(() => {
    const id = setInterval(() => {
      setCountdown((current) => {
        if (failure) return current
        if (current <= 0) return 0
        const next = current - 1
        if (next === 0 && !hasSucceeded.current && !timeoutFired.current) {
          timeoutFired.current = true
          setFailure(t('Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.'))
        }
        return next
      })
    }, 1000)
    return () => clearInterval(id)
  }, [failure, t])

  return (
    <div className="space-y-4">
      <div className="flex items-start gap-3">
        <span className="rounded-xl border border-primary/20 bg-primary/10 p-2.5 text-primary">
          {failure ? <CircleAlert size={20} className="text-red-300" /> : phase === 'launch' ? <LoaderCircle className="animate-spin" size={20} /> : <CheckCircle2 size={20} />}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold tracking-tight">{failure ? t('Ошибка запуска') : t('Запуск VM')}</h2>
          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{failure ? t('Проверьте причину ошибки ниже.') : localizeLaunchLine(lastLine)}</p>
        </div>
        {!failure && (
          <span className="shrink-0 rounded-md border border-primary/15 bg-primary/[0.07] px-2 py-1 text-[11px] tabular-nums text-primary">
            {countdown} {t('сек')}
          </span>
        )}
      </div>

      {failure && (
        <div role="alert" className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/10 p-4">
          <div>
            <p className="text-xs font-semibold text-red-200">{t('Причина ошибки')}</p>
            <p className="mt-1 whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-red-100">
              {localizeLaunchLine(failure)}
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => onFailed?.()}>
            {t('Вернуться к настройке')}
          </Button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-2">
        <div className={`rounded-lg border px-3 py-2.5 ${phase === 'launch' ? 'border-primary/30 bg-primary/[0.07]' : 'border-emerald-400/20 bg-emerald-400/[0.05]'}`}>
          <div className="flex items-center gap-2 text-[11px] font-medium">
            {phase === 'launch' ? <LoaderCircle size={13} className="animate-spin text-primary" /> : <CheckCircle2 size={13} className="text-emerald-300" />}
            {t('Запуск VM')}
          </div>
          <p className="mt-1 pl-5 text-[10px] text-muted-foreground">{t('Гипервизор и виртуальный диск')}</p>
        </div>
        <div className={`rounded-lg border px-3 py-2.5 ${phase === 'ip' ? 'border-primary/30 bg-primary/[0.07]' : 'border-white/[0.07] bg-white/[0.02]'}`}>
          <div className="flex items-center gap-2 text-[11px] font-medium">
            {phase === 'ip' ? <LoaderCircle size={13} className="animate-spin text-primary" /> : <span className="h-[13px] w-[13px] rounded-full border border-white/20" />}
            {t('Проверка сервиса')}
          </div>
          <p className="mt-1 pl-5 text-[10px] text-muted-foreground">{t('Ожидание API HighNet')}</p>
        </div>
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-secondary"
        role="progressbar"
        aria-label={t('Время ожидания запуска виртуальной машины')}
        aria-valuemin={0}
        aria-valuemax={VM_START_TIMEOUT_SEC}
        aria-valuenow={VM_START_TIMEOUT_SEC - countdown}
      >
        <div className="h-full rounded-full bg-primary transition-[width] duration-1000" style={{ width: `${Math.min(100, ((VM_START_TIMEOUT_SEC - countdown) / VM_START_TIMEOUT_SEC) * 100)}%` }} />
      </div>
        <p className="text-xs text-muted-foreground">{t('Мы пришлём уведомление, когда всё будет готово.')}</p>

      <Card className="border-white/[0.075] bg-card/85">
        <CardHeader className="flex-row items-center gap-2 space-y-0 p-4 pb-3">
          <Terminal size={15} className="text-primary" />
          <CardTitle className="text-sm">{t('Лог запуска')}</CardTitle>
        </CardHeader>
        <CardContent className="p-0">
          <div className="max-h-72 overflow-auto border-t border-white/[0.07] bg-black/20 p-3 font-mono text-[11px] leading-relaxed">
            {log.length ? log.map((line, index) => (
              <div key={`${index}-${line}`} className={`whitespace-pre-wrap break-words py-0.5 ${line.startsWith('✓') ? 'text-emerald-300' : line.startsWith('✗') ? 'text-red-300' : 'text-muted-foreground'}`}>
                {localizeLaunchLine(line)}
              </div>
            )) : (
              <div className="flex items-center gap-2 text-muted-foreground">
                <CircleAlert size={13} /> {t('Ожидание сообщений от запуска VM…')}
              </div>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
