import qrcode from 'qrcode-generator'

const QUIET_ZONE = 4

export function createQrMatrix(value: string) {
  if (!value) throw new Error('QR value must not be empty')
  const qr = qrcode(0, 'M')
  qr.addData(value)
  qr.make()
  const size = qr.getModuleCount()
  return Array.from({ length: size + QUIET_ZONE * 2 }, (_, row) =>
    Array.from({ length: size + QUIET_ZONE * 2 }, (_, col) => {
      const sourceRow = row - QUIET_ZONE
      const sourceCol = col - QUIET_ZONE
      return sourceRow >= 0 && sourceRow < size && sourceCol >= 0 && sourceCol < size
        ? qr.isDark(sourceRow, sourceCol)
        : false
    }),
  )
}

export function createQrRgba(value: string, pixelSize = 300) {
  if (!Number.isInteger(pixelSize) || pixelSize < 1) throw new Error('QR pixel size must be a positive integer')
  const matrix = createQrMatrix(value)
  const pixels = new Uint8Array(pixelSize * pixelSize * 4)
  for (let y = 0; y < pixelSize; y += 1) {
    const row = matrix[Math.floor(y * matrix.length / pixelSize)]!
    for (let x = 0; x < pixelSize; x += 1) {
      const dark = row[Math.floor(x * matrix.length / pixelSize)]!
      const offset = (y * pixelSize + x) * 4
      const shade = dark ? 17 : 255
      pixels[offset] = shade
      pixels[offset + 1] = shade
      pixels[offset + 2] = shade
      pixels[offset + 3] = 255
    }
  }
  return pixels
}
