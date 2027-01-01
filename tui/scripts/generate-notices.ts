import { readdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'

const nativePackageName = process.platform === 'win32'
  ? '@opentui/core-win32-x64'
  : process.platform === 'linux'
    ? '@opentui/core-linux-x64'
    : process.arch === 'arm64'
      ? '@opentui/core-darwin-arm64'
      : '@opentui/core-darwin-x64'
const nativePackage = join(import.meta.dir, '..', 'node_modules', ...nativePackageName.split('/'))
const names = (await readdir(nativePackage))
  .filter((name) => name === 'LICENSE' || name.startsWith('LICENSE-') || name === 'FFMPEG-SOURCE.md')
  .sort()
if (!names.some((name) => name === 'LICENSE-FFMPEG') || !names.some((name) => name === 'FFMPEG-SOURCE.md')) {
  throw new Error(`OpenTUI native package ${nativePackageName} is missing FFmpeg license/source notices`)
}
const sections = await Promise.all(names.map(async (name) => `## ${name}\n\n${await readFile(join(nativePackage, name), 'utf8')}`))
const output = `# HighNet TUI third-party notices\n\nBundled OpenTUI 0.9.18 ${nativePackageName} notices.\n\n${sections.join('\n\n')}`
await writeFile(join(import.meta.dir, '..', 'THIRD_PARTY_NOTICES.md'), output, 'utf8')
