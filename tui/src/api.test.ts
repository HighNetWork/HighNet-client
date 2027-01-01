import { describe, expect, it } from 'bun:test'
import { HighNetApi } from './api'

describe('HighNet local API client', () => {
  it('fetches a session token and sends it for mutations', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    const fetcher: typeof fetch = async (input, init) => {
      const url = String(input)
      calls.push({ url, init })
      if (url.endsWith('/session')) return Response.json({ token: 'test-token' })
      if (url.endsWith('/start')) return Response.json({ ok: true })
      return Response.json({})
    }
    const api = new HighNetApi('http://127.0.0.1:8765', fetcher)

    await api.initialize()
    await api.start({ gpu_sharing: true })

    expect(calls[0]?.url).toBe('http://127.0.0.1:8765/api/session')
    expect(new Headers(calls[1]?.init?.headers).get('X-HighNet-GUI-Token')).toBe('test-token')
    expect(calls[1]?.init?.method).toBe('POST')
  })

  it('surfaces backend errors instead of treating a rejected start as success', async () => {
    const fetcher: typeof fetch = async () => Response.json({ error: 'No compatible CUDA or Vulkan GPU' }, { status: 409 })
    const api = new HighNetApi('http://127.0.0.1:8765', fetcher)
    await expect(api.start({ gpu_sharing: true })).rejects.toThrow('No compatible CUDA or Vulkan GPU')
  })

  it('sends stop confirmation to the backend stop endpoint', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    const api = new HighNetApi('http://127.0.0.1:8765', async (input, init) => {
      calls.push({ url: String(input), init })
      return Response.json({ ok: true })
    })
    expect(await api.stop()).toEqual({ ok: true })
    expect(calls).toHaveLength(1)
    expect(calls[0]?.url).toBe('http://127.0.0.1:8765/api/stop')
    expect(calls[0]?.init?.method).toBe('POST')
    expect(calls[0]?.init?.body).toBe('{}')
  })

  it('uses the GUI-compatible VM device status endpoint', async () => {
    const urls: string[] = []
    const fetcher: typeof fetch = async (input) => {
      urls.push(String(input))
      return Response.json({ available: false })
    }
    const api = new HighNetApi('http://127.0.0.1:8765', fetcher)
    await api.deviceStatus()
    expect(urls).toEqual(['http://127.0.0.1:8765/api/device-status'])
  })

  it('can request the same ready notification as the GUI', async () => {
    let requestBody = ''
    const fetcher: typeof fetch = async (_input, init) => {
      requestBody = String(init?.body || '')
      return Response.json({ ok: true })
    }
    const api = new HighNetApi('http://127.0.0.1:8765', fetcher)
    await api.notifyVmReady('HighNet', 'VM ready')
    expect(JSON.parse(requestBody)).toEqual({ title: 'HighNet', body: 'VM ready' })
  })

  it('reads and persists the shared GUI language preference', async () => {
    const calls: Array<{ url: string; init?: RequestInit }> = []
    const fetcher: typeof fetch = async (input, init) => {
      calls.push({ url: String(input), init })
      return Response.json({ language: 'ru', ok: true })
    }
    const api = new HighNetApi('http://127.0.0.1:8765', fetcher)
    expect((await api.language()).language).toBe('ru')
    await api.setLanguage('de')
    expect(calls.map((call) => call.url)).toEqual([
      'http://127.0.0.1:8765/api/language',
      'http://127.0.0.1:8765/api/language',
    ])
    expect(JSON.parse(String(calls[1]?.init?.body))).toEqual({ language: 'de' })
  })
})
