const API = '/api'

let guiTokenPromise: Promise<string> | null = null

async function guiAuthorizationHeader(): Promise<Record<string, string>> {
  if (!guiTokenPromise) {
    guiTokenPromise = fetch(`${API}/session`, { cache: 'no-store' })
      .then(async (response) => {
        if (!response.ok) throw new Error('Could not establish a local GUI session')
        const data = await response.json()
        if (typeof data.token !== 'string' || !data.token) {
          throw new Error('Local GUI session token is missing')
        }
        return data.token
      })
      .catch((error) => {
        guiTokenPromise = null
        throw error
      })
  }
  return { 'X-HighNet-GUI-Token': await guiTokenPromise }
}

export interface ConfigResponse {
  host: { total_ram_mb: number; avail_ram_mb: number; cpu_cores: number }
  limits: {
    ram_mb: { min: number; max: number }
    cpu_cores: { min: number; max: number }
    disk_gb: { min: number; max: number }
  }
  last: { ram_mb: number; cpu_cores: number; disk_gb: number; gpu_sharing?: boolean; gpu_backend?: 'lupine' | 'llama' }
  disk: { cur_gb: number; allocated_gb: number; over_budget: boolean; resize_supported: boolean; free_gb_host: number }
  gpu_compatibility?: {
    state: 'candidate' | 'unavailable'
    can_start: boolean
    backends: Record<string, {
      state: 'candidate' | 'unavailable'
      selected_backend?: string | null
      backend?: string
      devices?: Array<string | Record<string, string | number | undefined>>
      excluded_devices?: Array<{ name: string; reason: string }>
      reason?: string | null
      backends?: Record<string, {
        state: 'candidate' | 'unavailable'
        devices?: Array<string | Record<string, string | number | undefined>>
        excluded_devices?: Array<{ name: string; reason: string }>
        reason?: string | null
        warning?: string
      }>
    }>
  }
  linux?: { qemu_available: boolean; kvm_available: boolean; image_path: string; image_available: boolean }
}

export interface StatusResponse {
  running: boolean
  launch_done: boolean
  log: string[]
  gpu_sharing?: boolean
  gpu_rpc_address?: string | null
  gpu_backend?: string | null
  gpu_transport?: string | null
  gpu_server_ready?: boolean
  gpu_client_connected?: boolean
  gpu_services?: Record<string, {
    state: 'ready' | 'partial' | 'restarting' | 'unavailable'
    backend?: string
    devices?: string[]
    excluded_devices?: Array<{ name: string; reason: string; backend?: string }>
    diagnostics?: string[]
    alternatives?: Record<string, {
      state: 'candidate' | 'unavailable'
      devices?: Array<string | Record<string, string | number | undefined>>
      excluded_devices?: Array<{ name: string; reason: string }>
      reason?: string | null
      warning?: string
    }>
    client_address?: string
    error?: string
    restart_attempt?: number
  }> | null
  gpu_host_devices?: Array<{
    name: string
    driver_version: string
    compute_cap: string
    memory_total_mib: number
    memory_used_mib: number
    utilization_percent: number
  }>
  pid?: number
  mode_text?: string
}

export interface DeviceStatusResponse {
  available: boolean
  /** unreachable = port 3004 unavailable; auth_required = guest rejected API key */
  reason?: 'unreachable' | 'auth_required'
  /** timeout | connection_refused | unreachable — подсказка с бэкенда (без утечки IP) */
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
    disk?: {
      totalSizeMB?: number
      freeSpaceMB?: number
      readSpeedMBps?: number
      writeSpeedMBps?: number
    }
  }
}

export async function fetchConfig(): Promise<ConfigResponse> {
  const r = await fetch(`${API}/config`)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

export async function fetchLanguagePreference(): Promise<string | null> {
  const r = await fetch(`${API}/language`)
  if (!r.ok) throw new Error(await r.text())
  const data = await r.json()
  return typeof data.language === 'string' ? data.language : null
}

export async function saveLanguagePreference(language: string): Promise<void> {
  const r = await fetch(`${API}/language`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...await guiAuthorizationHeader() },
    body: JSON.stringify({ language }),
  })
  if (!r.ok) throw new Error(await r.text())
}

export async function startVM(profile: { ram_mb: number; cpu_cores: number; disk_gb: number; gpu_sharing: boolean; gpu_backend: 'lupine' | 'llama' }): Promise<{ ok: boolean; error?: string }> {
  const r = await fetch(`${API}/start`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...await guiAuthorizationHeader() },
    body: JSON.stringify(profile),
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) return { ok: false, error: data.error || r.statusText }
  return data
}

export async function saveProfile(profile: {
  ram_mb: number
  cpu_cores: number
  disk_gb: number
  gpu_sharing: boolean
  gpu_backend: 'lupine' | 'llama'
}): Promise<void> {
  const r = await fetch(`${API}/profile`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...await guiAuthorizationHeader() },
    body: JSON.stringify(profile),
  })
  if (!r.ok) throw new Error(await r.text())
}

export async function stopVM(): Promise<{ ok: boolean; error?: string }> {
  const r = await fetch(`${API}/stop`, {
    method: 'POST',
    headers: await guiAuthorizationHeader(),
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) return { ok: false, error: data.error || r.statusText }
  return data
}

export async function fetchStatus(): Promise<StatusResponse> {
  const r = await fetch(`${API}/status`)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

/** Просит бэкенд показать системное уведомление Windows о готовности VM */
export async function notifyVmReady(title: string, body: string): Promise<void> {
  await fetch(`${API}/notify-vm-ready`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...await guiAuthorizationHeader() },
    body: JSON.stringify({ title, body }),
  })
}

/** Статус автозагрузки VM при входе в Windows */
export async function fetchAutostart(): Promise<{ enabled: boolean }> {
  const r = await fetch(`${API}/autostart`)
  if (!r.ok) throw new Error(await r.text())
  return r.json()
}

/** Включить или отключить автозагрузку VM при входе в Windows */
export async function setAutostart(enabled: boolean): Promise<{ ok: boolean; error?: string }> {
  const r = await fetch(`${API}/autostart`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...await guiAuthorizationHeader() },
    body: JSON.stringify({ enabled }),
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) return { ok: false, error: data.error || r.statusText }
  return data
}

export async function fetchDeviceStatus(): Promise<DeviceStatusResponse> {
  const r = await fetch(`${API}/device-status`, { cache: 'no-store' })
  if (!r.ok) return { available: false, reason: 'unreachable' }
  return r.json()
}
