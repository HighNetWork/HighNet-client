import { useEffect, useState } from 'react'
import {
  Activity, ArrowDown, ArrowUp, Check, CircleAlert, Cpu, ExternalLink,
  HardDrive, Link2, LoaderCircle, MemoryStick, Network, Server, Square, Trash2, Wifi,
} from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { Button } from '../components/ui/button'
import { Card, CardContent } from '../components/ui/card'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogMedia, AlertDialogTitle, AlertDialogTrigger,
} from '../components/ui/alert-dialog'
import { fetchStatus, fetchDeviceStatus, stopVM, type DeviceStatusResponse, type StatusResponse } from '../api'
import { useI18n } from '../i18n'

const TELEGRAM_DEVICE_URL = (deviceId: string) =>
  `https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=${encodeURIComponent(deviceId)}`

interface StatusScreenProps {
  onStopped?: () => void
}

export function StatusScreen({ onStopped }: StatusScreenProps) {
  const { t } = useI18n()
  const [running, setRunning] = useState(true)
  const [modeText, setModeText] = useState('—')
  const [gpuRpcAddress, setGpuRpcAddress] = useState<string | null>(null)
  const [gpuTransport, setGpuTransport] = useState<StatusResponse['gpu_transport']>(null)
  const [gpuBackend, setGpuBackend] = useState<string | null>(null)
  const [gpuServices, setGpuServices] = useState<NonNullable<StatusResponse['gpu_services']>>({})
  const [gpuClientConnected, setGpuClientConnected] = useState(false)
  const [hostGpus, setHostGpus] = useState<NonNullable<StatusResponse['gpu_host_devices']>>([])
  const [deviceStatus, setDeviceStatus] = useState<DeviceStatusResponse | null>(null)
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState<string | null>(null)
  const [stopDialogOpen, setStopDialogOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = async () => {
      if (cancelled) return
      try {
        const status = await fetchStatus()
        if (cancelled) return
        setRunning(status.running)
        setModeText(status.mode_text ?? '—')
        setGpuRpcAddress(status.gpu_sharing ? status.gpu_rpc_address ?? null : null)
        setGpuTransport(status.gpu_transport ?? null)
        setGpuBackend(status.gpu_backend ?? null)
        setGpuServices(status.gpu_services ?? {})
        setGpuClientConnected(status.gpu_client_connected ?? false)
        setHostGpus(status.gpu_host_devices ?? [])
        if (!status.running) {
          onStopped?.()
          return
        }
      } catch {
        // Keep showing the last known state if the status endpoint is temporarily unavailable.
      }
      if (!cancelled) timer = setTimeout(tick, 2000)
    }
    tick()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [onStopped])

  useEffect(() => {
    if (!running) return
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined
    const load = async () => {
      try {
        const status = await fetchDeviceStatus()
        if (cancelled) return
        setDeviceStatus(status)
        timer = setTimeout(load, status?.available ? 5000 : 2000)
      } catch {
        if (cancelled) return
        setDeviceStatus({ available: false, reason: 'unreachable' })
        timer = setTimeout(load, 2000)
      }
    }
    load()
    return () => { cancelled = true; if (timer) clearTimeout(timer) }
  }, [running])

  const handleStop = async () => {
    setStopping(true)
    setStopError(null)
    try {
      const result = await stopVM()
      if (!result.ok) {
         setStopError(result.error || t('Не удалось остановить VM'))
        return
      }
      setRunning(false)
      setStopDialogOpen(false)
      onStopped?.()
    } catch {
       setStopError(t('Не удалось связаться с локальным сервером'))
    } finally {
      setStopping(false)
    }
  }

  const perf = deviceStatus?.performance
  const info = deviceStatus?.deviceInfo
  const hasDevice = deviceStatus?.available && info
  const performanceItems = perf ? [
    { key: 'cpuIndex', label: 'CPU', icon: Cpu },
    { key: 'ramIndex', label: 'RAM', icon: MemoryStick },
    { key: 'gpuIndex', label: 'GPU', icon: Activity },
    { key: 'diskIndex', label: t('Диск'), icon: HardDrive },
    { key: 'internetDownloadIndex', label: t('Входящая сеть'), icon: ArrowDown },
    { key: 'internetUploadIndex', label: t('Исходящая сеть'), icon: ArrowUp },
  ] as const : []

  return (
    <AlertDialog
      open={stopDialogOpen}
      onOpenChange={(open) => {
        if (open) setStopError(null)
        if (!stopping) setStopDialogOpen(open)
      }}
    >
    <div className="space-y-4">
      {gpuRpcAddress && (
        <Card className="border-emerald-400/20 bg-emerald-400/[0.04]">
          <CardContent className="flex items-start gap-3 p-4">
            <Cpu size={16} className="mt-0.5 shrink-0 text-emerald-300" />
            <div className="min-w-0">
              <p className="text-xs font-semibold text-emerald-200">
                {t('Шеринг GPU активен')}
              </p>
              {gpuBackend && <p className="mt-0.5 text-[10px] text-muted-foreground">{gpuBackend}</p>}
              {Object.entries(gpuServices).map(([name, service]) => (
                <div key={name} className="mt-2 border-t border-white/[0.06] pt-2">
                  <p className="text-[11px] font-medium text-foreground">
                    {name === 'lupine' ? 'LUPINE' : name === 'llama' ? 'llama.cpp RPC' : name}
                    <span className={`ml-2 ${service.state === 'ready' ? 'text-emerald-300' : service.state === 'restarting' ? 'text-amber-300' : 'text-red-300'}`}>
                      {service.state}
                    </span>
                  </p>
                  {service.backend && <p className="text-[10px] text-muted-foreground">{service.backend}</p>}
                  {service.devices?.map((device) => <p key={device} className="text-[10px] text-muted-foreground">{device}</p>)}
                  {service.excluded_devices?.map((device) => (
                    <p key={`${device.backend || name}-${device.name}`} className="text-[10px] text-amber-300/90">{device.backend ? `${device.backend}: ` : ''}{device.name}: {device.reason}</p>
                  ))}
                  {Object.entries(service.alternatives ?? {}).map(([alternative, details]) => (
                    <p key={`${name}-${alternative}`} className="text-[10px] text-muted-foreground">
                      {alternative.toUpperCase()}: {details.state}{details.reason ? ` — ${details.reason}` : ''}
                    </p>
                  ))}
                  {service.diagnostics?.map((diagnostic) => <p key={diagnostic} className="text-[10px] text-amber-300/90">{diagnostic}</p>)}
                  {service.error && <p className="text-[10px] text-red-300/90">{service.error}</p>}
                </div>
              ))}
              {gpuTransport?.includes('lupine') && (
                <p className="mt-1 text-[11px] text-muted-foreground">
                  {gpuClientConnected ? t('Клиент VM подключён') : t('Ожидаем подключения LUPINE Client в VM')}
                </p>
              )}
              <p className="mt-1 text-[11px] text-muted-foreground">{t('RPC-адрес внутри VM')}</p>
              <code className="mt-1 block select-all text-xs text-foreground">{gpuRpcAddress}</code>
              {hostGpus.map((gpu) => (
                <p key={`${gpu.name}-${gpu.compute_cap}`} className="mt-1 text-[10px] text-muted-foreground">
                  {gpu.name} · {gpu.memory_used_mib}/{gpu.memory_total_mib} MiB · {gpu.utilization_percent}%
                </p>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
      <div className="flex items-center gap-3">
        <span className="relative flex h-3 w-3 shrink-0">
          {running && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400/50" />}
          <span className={`relative inline-flex h-3 w-3 rounded-full ${running ? 'bg-emerald-400' : 'bg-muted-foreground'}`} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold tracking-tight">{t('VM запущена')}</h2>
          <p className="truncate text-[11px] text-muted-foreground">{modeText}</p>
        </div>
        <span className={`rounded-full border px-2.5 py-1 text-[10px] font-medium ${running ? 'border-emerald-400/20 bg-emerald-400/[0.08] text-emerald-200' : 'border-white/10 bg-white/5 text-muted-foreground'}`}>
          {running ? t('РАБОТАЕТ') : t('ОСТАНОВЛЕНА')}
        </span>
        <AlertDialogTrigger
          onClick={() => setStopError(null)}
          render={
            <Button
              variant="destructive"
              size="sm"
              className="h-8 gap-1.5 px-2.5 text-xs"
              disabled={stopping || !running}
            />
          }
        >
          <Square size={13} fill="currentColor" />
          {t('Стоп')}
        </AlertDialogTrigger>
      </div>

      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogMedia><Trash2 size={20} strokeWidth={2} /></AlertDialogMedia>
          <AlertDialogTitle>{t('Остановить узел?')}</AlertDialogTitle>
          <AlertDialogDescription>
            {t('Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.')}
          </AlertDialogDescription>
          {stopError && (
            <p role="alert" className="mt-3 flex items-center justify-center gap-2 text-xs text-red-300">
              <CircleAlert size={14} />{stopError}
            </p>
          )}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel
            disabled={stopping}
            onClick={() => setStopDialogOpen(false)}
            className="h-9 border-white/10 bg-white/[0.04] text-xs hover:bg-white/[0.08]"
          >
            {t('Отмена')}
          </AlertDialogCancel>
          <AlertDialogAction
            disabled={stopping}
            onClick={handleStop}
            variant="destructive"
            className="h-9 border border-rose-400/10 bg-rose-500/15 text-xs text-rose-300 shadow-none hover:bg-rose-500/25 hover:text-rose-200"
          >
            {stopping && <LoaderCircle size={14} className="mr-1.5 animate-spin" />}
            {t('Остановить узел')}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>

      {hasDevice && deviceStatus && (
        <>
          <Card className="border-white/[0.075] bg-card/85">
            <CardContent className="p-4">
              <div className="flex items-start gap-3">
                <span className="rounded-lg bg-primary/10 p-2 text-primary"><Server size={17} /></span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold">{deviceStatus.name || t('Устройство')}</p>
                  {info?.hostname && <p className="mt-1 truncate text-[11px] text-muted-foreground">{info.hostname} · {info.platform} · {info.arch}</p>}
                </div>
              </div>
              <div className="mt-3 flex flex-wrap gap-2 border-t border-white/[0.07] pt-3">
                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10px] ${deviceStatus.isLinked ? 'bg-emerald-400/10 text-emerald-200' : 'bg-white/[0.06] text-muted-foreground'}`}>
                  {deviceStatus.isLinked ? <Check size={11} /> : <Link2 size={11} />}
                  {deviceStatus.isLinked ? t('Подключено') : t('Не подключено')}
                </span>
                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-[10px] ${deviceStatus.apiConnection ? 'bg-emerald-400/10 text-emerald-200' : 'bg-white/[0.06] text-muted-foreground'}`}>
                  <Wifi size={11} /> API {deviceStatus.apiConnection ? t('доступен') : t('недоступен')}
                </span>
              </div>
            </CardContent>
          </Card>

          {deviceStatus.id && (
            <details className="group rounded-xl border border-white/[0.075] bg-card/85">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 p-4 [&::-webkit-details-marker]:hidden">
                <span>
                  <span className="block text-sm font-semibold">{t('Подключение машины')}</span>
                  <span className="mt-1 block text-[11px] text-muted-foreground">{t('QR-код и ссылка для Telegram')}</span>
                </span>
                <span className="rounded-md border border-white/10 px-2.5 py-1.5 text-[11px] font-medium transition group-open:bg-primary/10 group-open:text-primary">{t('Показать QR')}</span>
              </summary>
              <div className="flex items-center gap-3 border-t border-white/[0.07] p-4">
                <a
                  className="shrink-0 rounded-lg border border-white/10 bg-white p-2 transition hover:scale-[1.02]"
                  href={TELEGRAM_DEVICE_URL(deviceStatus.id)}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={t('Открыть Telegram')}
                >
                  <QRCodeSVG value={TELEGRAM_DEVICE_URL(deviceStatus.id)} size={88} level="M" />
                </a>
                <div className="min-w-0">
                  <p className="text-xs leading-relaxed text-muted-foreground">{t('Отсканируйте QR-код, чтобы подключить устройство в приложении.')}</p>
                  <a
                    className="mt-3 inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90"
                    href={TELEGRAM_DEVICE_URL(deviceStatus.id)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <ExternalLink size={13} /> {t('Открыть Telegram')}
                  </a>
                </div>
              </div>
            </details>
          )}

          {perf && (
            <section>
                <div className="mb-2 flex items-center gap-2 text-xs font-semibold">
                  <Activity size={14} className="text-primary" /> {t('Индексы производительности')}
              </div>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                {performanceItems.map(({ key, label, icon: Icon }) => (
                  <Card key={key} className="border-white/[0.075] bg-card/85">
                    <CardContent className="p-3">
                      <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground"><Icon size={13} />{label}</div>
                      <p className="mt-1 text-base font-semibold tabular-nums">{perf[key] ?? '—'}</p>
                    </CardContent>
                  </Card>
                ))}
              </div>
            </section>
          )}

          <section className="space-y-2">
            {info?.cpu && <InfoCard icon={Cpu} title={t('Ядра CPU')} value={`${info.cpu.cores ?? '—'} ${t('всего')} · ${info.cpu.freeCores ?? '—'} ${t('свободно')}`} />}
            {info?.ram && <InfoCard icon={MemoryStick} title={t('Память')} value={`${(info.ram.totalMB ?? 0) - (info.ram.freeMB ?? 0)} / ${info.ram.totalMB ?? '—'} MB`} />}
            {info?.disk && <InfoCard icon={HardDrive} title={t('Диск')} value={`${((info.disk.freeSpaceMB ?? 0) / 1024).toFixed(1)} / ${((info.disk.totalSizeMB ?? 0) / 1024).toFixed(1)} GB`} />}
            {info?.disk && (info.disk.readSpeedMBps !== undefined || info.disk.writeSpeedMBps !== undefined) && (
              <InfoCard icon={Network} title={t('Дисковый I/O')} value={`↓ ${info.disk.readSpeedMBps ?? 0} · ↑ ${info.disk.writeSpeedMBps ?? 0} MB/s`} />
            )}
          </section>
        </>
      )}

      {running && !hasDevice && (
        <Card className="border-white/[0.075] bg-card/85">
          <CardContent className="flex items-start gap-3 p-4">
            {deviceStatus?.reason === 'unreachable' || deviceStatus?.reason === 'auth_required'
              ? <CircleAlert className="mt-0.5 shrink-0 text-amber-300" size={16} />
              : <LoaderCircle className="mt-0.5 shrink-0 animate-spin text-primary" size={16} />}
            <p className="text-xs leading-relaxed text-muted-foreground">
              {deviceStatus?.reason === 'unreachable'
                ? t('Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.')
                : deviceStatus?.reason === 'auth_required'
                  ? t('VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.')
                : t('Ожидаем сервис на проброшенном порту 3004…')}
            </p>
          </CardContent>
        </Card>
      )}
    </div>
    </AlertDialog>
  )
}

function InfoCard({ icon: Icon, title, value }: { icon: typeof Cpu; title: string; value: string }) {
  const { t } = useI18n()
  return (
    <Card className="border-white/[0.075] bg-card/85">
      <CardContent className="flex items-center gap-2.5 p-3">
        <Icon size={15} className="shrink-0 text-primary" />
        <span className="text-[11px] text-muted-foreground">{t(title)}</span>
        <span className="ml-auto text-right text-xs font-medium tabular-nums">{value}</span>
      </CardContent>
    </Card>
  )
}
