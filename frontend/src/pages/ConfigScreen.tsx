import { useState, useEffect } from 'react'
import { AlertCircle, HardDrive, MemoryStick, Play, Cpu } from 'lucide-react'
import { Button } from '../components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card'
import { Slider } from '../components/ui/slider'
import { Switch } from '../components/ui/switch'
import { fetchConfig, saveProfile, startVM, fetchAutostart, setAutostart, type ConfigResponse } from '../api'
import { ResourceSetupSkeleton } from '../components/ResourceSetupSkeleton'
import { useI18n } from '../i18n'

interface ConfigScreenProps {
  onStart: () => void
  onConfigLoaded?: (config: ConfigResponse) => void
  onAlreadyRunning?: () => void
}

export function ConfigScreen({ onStart, onConfigLoaded, onAlreadyRunning }: ConfigScreenProps) {
  const { t } = useI18n()
  const [config, setConfig] = useState<ConfigResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [ram, setRam] = useState(2048)
  const [cpu, setCpu] = useState(2)
  const [disk, setDisk] = useState(50)
  const [starting, setStarting] = useState(false)
  const [autostart, setAutostartState] = useState(false)
  const [gpuSharing, setGpuSharing] = useState(false)
  const [gpuBackend, setGpuBackend] = useState<'lupine' | 'llama'>('lupine')
  const [autostartSaving, setAutostartSaving] = useState(false)

  useEffect(() => {
    let cancelled = false
    fetchConfig()
      .then((c) => {
        if (cancelled) return
        setConfig(c)
        setRam(c.last.ram_mb)
        setCpu(c.last.cpu_cores)
        setDisk(c.last.disk_gb)
        setGpuSharing(c.last.gpu_sharing ?? false)
        setGpuBackend(c.last.gpu_backend ?? 'lupine')
        onConfigLoaded?.(c)
      })
      .catch((e) => !cancelled && setError(String(e.message)))
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [onConfigLoaded])

  useEffect(() => {
    if (!config) return
    const timer = window.setTimeout(() => {
      void saveProfile({
        ram_mb: ram,
        cpu_cores: cpu,
        disk_gb: disk,
        gpu_sharing: gpuSharing,
        gpu_backend: gpuBackend,
      }).catch(() => {
        // The current selection remains usable; it will be retried on the next change.
      })
    }, 350)
    return () => window.clearTimeout(timer)
  }, [config, ram, cpu, disk, gpuSharing, gpuBackend])

  useEffect(() => {
    let cancelled = false
    fetchAutostart()
      .then((a) => { if (!cancelled) setAutostartState(a.enabled) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])

  const handleAutostartChange = async (enabled: boolean) => {
    setAutostartSaving(true)
    const result = await setAutostart(enabled)
    setAutostartSaving(false)
    if (result.ok) setAutostartState(enabled)
    else setError(t(result.error || 'Не удалось изменить автозапуск'))
  }

  const handleGpuSharingChange = (enabled: boolean) => {
    const compatibility = config?.gpu_compatibility
    if (enabled && !compatibility?.can_start) {
      const reasons = Object.entries(compatibility?.backends ?? {})
        .map(([name, backend]) => `${name}: ${backend.reason || 'no compatible GPU detected'}`)
        .join('; ')
      setError(`${t('GPU sharing unavailable.')} ${reasons}`.trim())
      return
    }
    setError(null)
    setGpuSharing(enabled)
  }

  const handleStart = async () => {
    if (!config) return
    if (gpuSharing && !config.gpu_compatibility?.can_start) {
      const reasons = Object.entries(config.gpu_compatibility?.backends ?? {})
        .map(([name, backend]) => `${name}: ${backend.reason || 'no compatible GPU detected'}`)
        .join('; ')
      setError(`${t('GPU sharing unavailable.')} ${reasons}`.trim())
      return
    }
    setStarting(true)
    setError(null)
    try {
      const result = await startVM({ ram_mb: ram, cpu_cores: cpu, disk_gb: disk, gpu_sharing: gpuSharing, gpu_backend: gpuBackend })
      if (result.ok) onStart()
      else if ((result.error || '').includes('уже запущена')) onAlreadyRunning?.()
      else setError(t(result.error || 'Ошибка запуска'))
    } catch (e) {
      console.error('[HighNet] VM start request failed', e)
      setError(t(e instanceof Error ? e.message : 'Ошибка запуска'))
    } finally {
      setStarting(false)
    }
  }

  if (loading) return <ResourceSetupSkeleton />
  if (error && !config) {
    return <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/10 p-4 text-sm text-red-200">{error}</p>
  }
  if (!config) return null

  const { limits, disk: diskInfo } = config
  const resourceCards = [
    { title: t('Оперативная память'), icon: MemoryStick, min: limits.ram_mb.min, max: limits.ram_mb.max, value: ram, unit: 'MB', step: 256, set: setRam },
    { title: t('Ядра CPU'), icon: Cpu, min: limits.cpu_cores.min, max: limits.cpu_cores.max, value: cpu, unit: '', step: 1, set: setCpu },
    {
      title: t('Размер диска'), icon: HardDrive, min: limits.disk_gb.min, max: limits.disk_gb.max,
      value: disk, unit: 'GB', step: 1, set: setDisk,
      disabled: !diskInfo.resize_supported || diskInfo.over_budget,
      rangeText: diskInfo.over_budget ? t('Текущий виртуальный диск выше безопасного лимита') : undefined,
      note: diskInfo.over_budget
        ? t('Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.')
        : diskInfo.resize_supported && diskInfo.cur_gb > limits.disk_gb.min
          ? t('Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.')
          : undefined,
    },
  ]

  return (
    <div className="space-y-5">
      <section aria-labelledby="host-limits-title" className="space-y-2">
        <div className="flex items-center justify-between">
          <h2 id="host-limits-title" className="text-xs font-semibold tracking-wide">{t('Ограничения хоста')}</h2>
          <span className="text-[10px] text-muted-foreground">{t('Доступно для VM')}</span>
        </div>
      <div className="mb-4 flex items-start gap-2 rounded-lg border border-white/[0.07] bg-white/[0.025] px-3.5 py-3 text-xs leading-relaxed text-muted-foreground">
        <span className="mt-0.5 shrink-0 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-semibold text-primary">HOST</span>
          <span>CPU {config.host.cpu_cores} · RAM {config.host.avail_ram_mb} / {config.host.total_ram_mb} MB · {t('Диск')} {config.disk.free_gb_host} GB</span>
      </div>
      </section>

      <section aria-labelledby="vm-resources-title" className="space-y-2">
        <div>
          <h2 id="vm-resources-title" className="text-xs font-semibold tracking-wide">{t('Ресурсы виртуальной машины')}</h2>
          <p className="mt-1 text-[10px] text-muted-foreground">{t('Настройте выделенные ресурсы перед запуском')}</p>
        </div>
        <div className="space-y-2">
      {resourceCards.map(({ title, icon: Icon, min, max, value, unit, step, set, disabled, note, rangeText }) => (
        <Card key={title} className="border-white/[0.075] bg-card/85 backdrop-blur-xl">
          <CardHeader className="flex-row items-center gap-2.5 space-y-0 p-4 pb-2">
            <span className="rounded-lg bg-primary/10 p-2 text-primary"><Icon size={16} /></span>
            <div className="min-w-0 flex-1">
              <CardTitle className="text-sm">{title}</CardTitle>
              <p className="mt-1 text-[11px] text-muted-foreground">{rangeText ?? `${min} – ${max} ${unit}`}</p>
            </div>
            <span className="rounded-md border border-primary/15 bg-primary/[0.07] px-2 py-1 text-xs font-semibold tabular-nums text-primary">
              {diskInfo.over_budget && title === t('Размер диска') ? t('Заблокировано') : `${value}${unit ? ` ${unit}` : ''}`}
            </span>
          </CardHeader>
          <CardContent className="px-4 pb-4 pt-3">
            {diskInfo.over_budget && title === t('Размер диска') ? (
              <div className="space-y-1 text-[11px] text-muted-foreground">
                <p>{t('Виртуальный размер образа')}: {diskInfo.cur_gb} GB</p>
                <p>{t('Физически занято на хосте')}: {diskInfo.allocated_gb} GB · {t('Свободно')}: {diskInfo.free_gb_host} GB</p>
                <p>{t('Безопасный предел по текущему месту')}: {limits.disk_gb.max} GB</p>
              </div>
            ) : (
              <Slider
                min={min}
                max={max}
                step={step}
                value={[value]}
                onValueChange={(next) => set(next[0] ?? min)}
                disabled={disabled}
                aria-label={title}
              />
            )}
            {!diskInfo.resize_supported && title === t('Размер диска') && (
              <p className="mt-2 text-[11px] text-amber-200/80">
                {t('qemu-img не найден — изменение диска отключено')}
              </p>
            )}
            {note && <p className="mt-2 text-[11px] text-muted-foreground">{note}</p>}
          </CardContent>
        </Card>
      ))}
        </div>
      </section>

      <section aria-labelledby="startup-options-title" className="space-y-2">
      <h2 id="startup-options-title" className="text-xs font-semibold tracking-wide">{t('Параметры запуска')}</h2>
      <Card className="border-white/[0.075] bg-card/85 backdrop-blur-xl">
        <CardContent className="flex items-start gap-3 p-4">
          <Switch
            checked={gpuSharing}
            onCheckedChange={handleGpuSharingChange}
            id="gpu-sharing"
          />
          <label htmlFor="gpu-sharing" className="flex-1 cursor-pointer">
            <span className="block text-xs font-medium">{t('Шеринг GPU')}</span>
            <span className="mt-1 block text-[10px] leading-relaxed text-muted-foreground">
              {t('Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.')}
            </span>
            <span className="mt-1 block text-[10px] leading-relaxed text-muted-foreground">
              {t('Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.')}
            </span>
            <span className="mt-1 block text-[10px] leading-relaxed text-amber-200/80">
              {t('На хосте могут использоваться дополнительные RAM и место на диске.')}
            </span>
          </label>
        </CardContent>
        {config.gpu_compatibility && (
          <CardContent className="space-y-2 border-t border-white/[0.06] pt-3">
            <p className="text-[10px] leading-relaxed text-muted-foreground">
              {config.gpu_compatibility.can_start
                ? `${t('GPU RPC backend')}: ${Object.entries(config.gpu_compatibility.backends).filter(([, value]) => value.state === 'candidate').map(([key]) => key).join(', ')}`
                : t('GPU sharing unavailable.')}
              {' · '}{t('Предварительная проверка; готовность подтверждается запуском backend.')}
            </p>
            {Object.entries(config.gpu_compatibility.backends).map(([name, backend]) => (
              <div key={name} className="rounded-md border border-white/[0.06] bg-background/40 p-2">
                <p className="text-[10px] font-medium text-foreground">
                  {name === 'llama' ? `llama.cpp${backend.selected_backend ? ` (${backend.selected_backend})` : ''}` : 'LUPINE'}
                  <span className={`ml-2 ${backend.state === 'candidate' ? 'text-emerald-300' : 'text-red-300'}`}>{t(backend.state === 'candidate' ? 'Обнаружен кандидат' : 'Недоступен')}</span>
                </p>
                {backend.devices?.map((device, index) => (
                  <p key={`${name}-device-${index}`} className="text-[10px] text-muted-foreground">
                    {typeof device === 'string' ? device : `${device.name || JSON.stringify(device)}${device.warning ? ` — ${device.warning}` : ''}`}
                  </p>
                ))}
                {backend.excluded_devices?.map((device, index) => (
                  <p key={`${name}-excluded-${index}`} className="text-[10px] text-amber-300/90">{device.name}: {device.reason}</p>
                ))}
                {backend.reason && <p className="text-[10px] text-red-300/90">{backend.reason}</p>}
                {Object.entries(backend.backends ?? {}).map(([subName, sub]) => (
                  <p key={`${name}-${subName}`} className="text-[10px] text-muted-foreground">
                    {subName.toUpperCase()}: {t(sub.state === 'candidate' ? 'Обнаружен кандидат' : 'Недоступен')}{sub.reason ? ` — ${sub.reason}` : ''}
                    {sub.devices?.length ? ` · ${sub.devices.map((device) => typeof device === 'string' ? device : device.name || '').filter(Boolean).join(', ')}` : ''}
                  </p>
                ))}
              </div>
            ))}
          </CardContent>
        )}
      </Card>
      <Card className="border-white/[0.075] bg-card/85 backdrop-blur-xl">
        <CardContent className="flex items-center gap-3 p-4">
          <Switch
            checked={autostart}
            onCheckedChange={handleAutostartChange}
            disabled={autostartSaving}
            id="autostart"
          />
          <label htmlFor="autostart" className="flex-1 cursor-pointer">
            <span className="block text-xs font-medium">{t('Запускать VM при входе в систему')}</span>
            <span className="mt-1 block text-[10px] leading-relaxed text-muted-foreground">{t('Автозапуск через службу пользователя systemd')}</span>
          </label>
        </CardContent>
      </Card>
      </section>

      {error && (
        <p role="alert" className="flex items-center gap-2 text-xs text-red-300"><AlertCircle size={15} />{error}</p>
      )}
      <Button className="w-full gap-2 bg-primary font-semibold text-primary-foreground hover:bg-primary/90" size="lg" onClick={handleStart} disabled={starting || (gpuSharing && config.gpu_compatibility?.can_start === false)}>
        <Play size={16} fill="currentColor" />
        {starting ? t('Запуск…') : t('Запустить VM')}
      </Button>
    </div>
  )
}
