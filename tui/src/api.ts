export type GpuService = {
  state?: string
  backend?: string
  devices?: Array<string | { name?: string; warning?: string }>
  excluded_devices?: Array<{ name: string; reason: string; backend?: string }>
  diagnostics?: string[]
  alternatives?: Record<string, {
    state?: string
    devices?: Array<string | Record<string, string | number | undefined>>
    excluded_devices?: Array<{ name: string; reason: string }>
    reason?: string | null
    warning?: string
  }>
  client_address?: string
  restart_attempt?: number
  error?: string
  reason?: string
  selected_backend?: string
  backends?: Record<string, GpuService>
}

export type Config = {
  host: { total_ram_mb: number; avail_ram_mb: number; cpu_cores: number }
  limits: {
    ram_mb: { min: number; max: number }
    cpu_cores: { min: number; max: number }
    disk_gb: { min: number; max: number }
  }
  last: { ram_mb: number; cpu_cores: number; disk_gb: number; gpu_sharing?: boolean; gpu_backend?: 'lupine' | 'llama' }
  disk: { cur_gb: number; allocated_gb: number; over_budget: boolean; resize_supported: boolean; free_gb_host: number }
  gpu_compatibility?: { can_start: boolean; state: string; backends: Record<string, GpuService> }
}

export type Status = {
  running: boolean
  launch_done: boolean
  log: string[]
  mode_text?: string
  pid?: number
  gpu_sharing?: boolean
  gpu_backend?: string
  gpu_transport?: string
  gpu_server_ready?: boolean
  gpu_rpc_address?: string
  gpu_services?: Record<string, GpuService>
  gpu_client_connected?: boolean
  gpu_host_devices?: Array<{ name: string; driver_version?: string; compute_cap?: string; memory_used_mib?: number; memory_total_mib?: number; utilization_percent?: number }>
}

export type DeviceStatus = {
  available: boolean
  reason?: 'unreachable'
  error_kind?: string
  id?: string
  name?: string
  isLinked?: boolean
  apiConnection?: boolean
  performance?: {
    cpuIndex?: number
    ramIndex?: number
    gpuIndex?: number
    diskIndex?: number
    internetDownloadIndex?: number
    internetUploadIndex?: number
  }
  deviceInfo?: {
    hostname?: string
    platform?: string
    arch?: string
    cpu?: { cores?: number; freeCores?: number }
    ram?: { totalMB?: number; freeMB?: number }
    disk?: { totalSizeMB?: number; freeSpaceMB?: number; readSpeedMBps?: number; writeSpeedMBps?: number }
  }
}

export type ApiResult<T> = T & { ok?: boolean; error?: string }

export class HighNetApi {
  private token = ''
  private readonly apiBaseUrl: string

  constructor(baseUrl: string, private readonly fetcher: typeof fetch = fetch) {
    this.apiBaseUrl = `${baseUrl.replace(/\/$/, '')}/api`
  }

  private async request<T>(path: string, method = 'GET', body?: unknown): Promise<ApiResult<T>> {
    const response = await this.fetcher(`${this.apiBaseUrl}${path}`, {
      method,
      headers: {
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(this.token ? { 'X-HighNet-GUI-Token': this.token } : {}),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: AbortSignal.timeout(30_000),
    })
    const data = await response.json().catch(() => ({})) as ApiResult<T>
    if (!response.ok) throw new Error(data.error || `${response.status} ${response.statusText}`)
    return data
  }

  async initialize() {
    const session = await this.request<{ token: string }>('/session')
    this.token = session.token
  }

  config() { return this.request<Config>('/config') }
  status() { return this.request<Status>('/status') }
  deviceStatus() { return this.request<DeviceStatus>('/device-status') }
  autostart() { return this.request<{ enabled: boolean }>('/autostart') }
  language() { return this.request<{ language: string | null }>('/language') }
  setLanguage(language: string) { return this.request<{ ok: boolean; error?: string }>('/language', 'POST', { language }) }
  saveProfile(profile: unknown) { return this.request<{ ok: boolean }>('/profile', 'POST', profile) }
  setAutostart(enabled: boolean) { return this.request<{ ok: boolean; enabled: boolean }>('/autostart', 'POST', { enabled }) }
  start(profile: unknown) { return this.request<{ ok: boolean }>('/start', 'POST', profile) }
  stop() { return this.request<{ ok: boolean }>('/stop', 'POST', {}) }
  notifyVmReady(title: string, body: string) { return this.request<{ ok: boolean }>('/notify-vm-ready', 'POST', { title, body }) }
}
