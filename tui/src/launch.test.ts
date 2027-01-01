import { describe, expect, it } from 'bun:test'
import { waitForVmReady } from './launch'
import type { DeviceStatus, Status } from './api'

const running = (patch: Partial<Status> = {}): Status => ({ running: true, launch_done: true, log: [], ...patch })

describe('VM startup lifecycle', () => {
  it('waits for launch completion and the same VM device readiness as the GUI', async () => {
    const statuses = [
      { running: false, launch_done: false, log: ['QEMU starting'] },
      running(),
      running(),
    ] satisfies Status[]
    const devices: DeviceStatus[] = [{ available: false }, { available: true, name: 'node' }]
    const phases: string[] = []
    const delays: number[] = []
    const outcome = await waitForVmReady({
      status: async () => statuses.shift()!,
      deviceStatus: async () => devices.shift()!,
    }, {
      now: () => 0,
      delay: async (ms) => { delays.push(ms) },
      onPhase: (phase) => phases.push(phase),
    })

    expect(outcome.kind).toBe('ready')
    expect(phases).toEqual(['launch', 'device', 'device'])
    expect(delays).toEqual([800, 2000])
  })

  it('surfaces backend launch failure without requesting a stop', async () => {
    const outcome = await waitForVmReady({
      status: async () => ({ running: false, launch_done: true, log: ['✗ GPU startup failed'] }),
      deviceStatus: async () => ({ available: false }),
    }, { now: () => 0, delay: async () => {} })
    expect(outcome).toMatchObject({ kind: 'failed', error: '✗ GPU startup failed' })
  })

  it('times out without stopping or resetting the VM', async () => {
    let time = 0
    let stopRequests = 0
    const api = {
      status: async () => running(),
      deviceStatus: async () => ({ available: false }),
      stop: async () => { stopRequests += 1 },
    }
    const outcome = await waitForVmReady(api, {
      timeoutMs: 2000,
      now: () => time,
      delay: async (ms) => { time += ms },
    })
    expect(outcome.kind).toBe('timeout')
    expect(stopRequests).toBe(0)
  })
})
