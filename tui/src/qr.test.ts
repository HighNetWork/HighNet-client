import { describe, expect, it } from 'bun:test'
import { createQrMatrix, createQrRgba } from './qr'

describe('device pairing QR', () => {
  it('encodes the complete Telegram device URL, not a truncated short QR payload', () => {
    const url = 'https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=highnet-device-123456'
    const matrix = createQrMatrix(url)
    const coreSize = matrix.length - 8

    expect(coreSize).toBeGreaterThan(21)
    expect(matrix).toHaveLength(coreSize + 8)
    expect(matrix.every((row) => row.length === matrix.length)).toBe(true)
    expect(matrix[0]!.every((cell) => !cell)).toBe(true)
    expect(matrix.every((row) => !row[0] && !row.at(-1))).toBe(true)
    expect(matrix[4]![4]).toBe(true)
  })

  it('rejects an empty QR payload', () => {
    expect(() => createQrMatrix('')).toThrow('QR value must not be empty')
  })

  it('creates a compact 300-by-300 opaque raster with a white quiet zone', () => {
    const pixels = createQrRgba('https://t.me/HighNetBot/HighNetwork?startapp=_deviceID=test-device-123', 300)
    expect(pixels).toHaveLength(300 * 300 * 4)
    expect([...pixels.slice(0, 4)]).toEqual([255, 255, 255, 255])
    expect(() => createQrRgba('test', 0)).toThrow('QR pixel size must be a positive integer')
  })
})
