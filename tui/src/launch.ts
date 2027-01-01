import { launchPhase } from './model'
import type { DeviceStatus, Status } from './api'

export type LaunchPhase = 'launch' | 'device'
export type LaunchOutcome =
  | { kind: 'ready'; status: Status; device: DeviceStatus }
  | { kind: 'failed'; error: string; status: Status }
  | { kind: 'timeout' }

export type LaunchApi = {
  status(): Promise<Status>
  deviceStatus(): Promise<DeviceStatus>
}

export async function waitForVmReady(
  api: LaunchApi,
  options: {
    timeoutMs?: number
    now?: () => number
    delay?: (ms: number) => Promise<void>
    onStatus?: (status: Status) => void
    onPhase?: (phase: LaunchPhase) => void
    onError?: (error: unknown) => void
  } = {},
): Promise<LaunchOutcome> {
  const timeoutMs = options.timeoutMs ?? 300_000
  const now = options.now ?? Date.now
  const delay = options.delay ?? ((ms) => new Promise<void>((resolve) => setTimeout(resolve, ms)))
  const startedAt = now()
  let phase: LaunchPhase = 'launch'

  while (now() - startedAt < timeoutMs) {
    try {
      const status = await api.status()
      options.onStatus?.(status)
      const next = launchPhase(status)
      if (next === 'failed') {
        return {
          kind: 'failed',
          status,
          error: [...status.log].reverse().find((line) => line.startsWith('✗')) || 'VM stopped before startup completed.',
        }
      }
      if (next === 'device') {
        phase = 'device'
        options.onPhase?.(phase)
        const device = await api.deviceStatus()
        if (device.available) return { kind: 'ready', status, device }
      } else {
        phase = 'launch'
        options.onPhase?.(phase)
      }
    } catch (error) {
      options.onError?.(error)
    }
    await delay(phase === 'launch' ? 800 : 2000)
  }
  return { kind: 'timeout' }
}
