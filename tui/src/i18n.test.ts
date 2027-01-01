import { describe, expect, it } from 'bun:test'
import { detectSystemLanguage, languages, localizeTui } from './i18n'

describe('shared GUI language integration', () => {
  it('uses the GUI-supported language set and localizes the primary screen labels', () => {
    expect(languages.map((language) => language.code)).toEqual(['ru', 'en', 'de', 'es', 'fr', 'zh'])
    expect(localizeTui('NODE SETUP', 'ru')).toBe('Настройка узла')
    expect(localizeTui('NODE SETUP', 'en')).toBe('NODE SETUP')
    expect(localizeTui('NODE SETUP', 'de')).toBe('Knoten einrichten')
    expect(['ru', 'en', 'de', 'es', 'fr', 'zh']).toContain(detectSystemLanguage())
  })

  it('localizes the redesigned node overview sections and host metrics', () => {
    expect(localizeTui('NODE OVERVIEW', 'ru')).toBe('Состояние узла')
    expect(localizeTui('VM RESOURCE ALLOCATION', 'ru')).toBe('Ресурсы виртуальной машины')
    expect(localizeTui('GPU ACCELERATION', 'ru')).toBe('Ускорение GPU')
    expect(localizeTui('Host RAM 9.7 / 16 GB free', 'ru')).toBe('ОЗУ хоста 9.7 / 16 GB свободно')
  })

  it('localizes common setup, GPU, and service-status sentences in every non-English UI language', () => {
    const labels = [
      'NODE OVERVIEW',
      'GPU PREFLIGHT',
      'GPU STATUS',
      'VM STATUS',
      'VM LOGS',
      '1 ENTRY',
      '2 ENTRIES',
      'No VM log entries yet.',
      'VM STATE',
      'GPU SHARING',
      'VM DEVICE',
      'Stop virtual machine',
      'no device',
      'RPC endpoint',
      'GPU ON',
      'GPU OFF',
      'RPC READY',
      'RPC STARTING',
      'ACTIONS',
      'GPU ACCELERATION',
      'Virtual disk',
      'Host CPU  8 logical cores',
      'Host RAM 4.0 / 8.0 GB free',
      'Host disk  100 GB free',
      'API ONLINE',
      'llama.cpp READY',
      'No compatible GPU detected.',
      'LUPINE for NVIDIA · llama.cpp RPC supports CUDA / Vulkan.',
      'GPU and VM services start with the node.',
      'Language',
      'Toggle sharing',
      'Preflight candidates are not active until VM launch and service readiness.',
      'selected RPC backend',
      'NVIDIA can use CUDA; compatible GPUs can use Vulkan through llama.cpp RPC.',
      'Start VM when you sign in',
      'Uses compatible host GPU devices inside the VM.',
      'Waiting for LUPINE client in VM',
      'Service on VM port 3004 is unreachable.',
      'Disk resizing unavailable · qemu-img was not found.',
      'Current image exceeds minimum size · shrinking is not supported.',
      '↑/↓ Select  ←/→ Change  Enter Activate  Ctrl+B Setup  Ctrl+D GPU  Ctrl+L Logs  Esc Close TUI',
      'BACKEND CANDIDATES',
      'COMPATIBILITY DETAILS',
      'BACKEND',
      'DEVICE / RESULT',
      'No compatible device',
      'CANDIDATE',
      'DIAGNOSTICS / EXCLUDED DEVICES',
      'RPC SERVICE HEALTH',
      'BACKEND / DEVICE',
      'DEVICE',
      'EXCLUDED',
      'No GPU backend is active',
      'No GPU backend is active.',
      'CONFIRM STOP',
      'Stop the virtual machine?',
      'Active VM operations may be interrupted.',
      'Confirm stop',
      'Confirm selection',
      'Select',
      'Cancel',
      'STARTUP ERROR',
      'BACKEND UNAVAILABLE',
      'SESSION CONFLICT',
      'ANOTHER SESSION IS RUNNING',
      'another session is still running',
      'A HighNet VM/session is already active.',
      'No existing VM or GPU service was stopped.',
      'The VM was not stopped automatically.',
      'Check status',
      'Launch logs',
      'Live status',
      'STARTUP PIPELINE',
      'Checking VM status…',
      'Connecting to the local HighNet API…',
      'DECENTRALIZED COMPUTE',
      'TERMINAL NODE CONSOLE',
      'Loading dashboard…',
      'Virtual machine + GPU RPC',
      'HighNet device API',
      'Starting QEMU and GPU services…',
      'VM is running; startup stage complete.',
      'Waiting for VM service on port 3004…',
      'Starts after the virtual machine is ready.',
    ]
    for (const language of ['ru', 'de', 'es', 'fr', 'zh'] as const) {
      for (const label of labels) expect(localizeTui(label, language), `${language}: ${label}`).not.toBe(label)
    }
    expect(localizeTui('Start VM when you sign in', 'de')).toBe('VM bei der Anmeldung starten')
    expect(localizeTui('Waiting for LUPINE client in VM', 'fr')).toBe('En attente du client LUPINE dans la VM')
    expect(localizeTui('GPU ACCELERATION', 'de')).toBe('GPU-Beschleunigung')
    expect(localizeTui('GPU and VM services start with the node.', 'zh')).toBe('GPU 和 VM 服务将随节点启动。')
    expect(localizeTui('API ONLINE', 'de')).toBe('API verfügbar')
    expect(localizeTui('Language', 'de')).toBe('Sprache')
    expect(localizeTui('ACTIONS', 'es')).toBe('Acciones')
    expect(localizeTui('BACKEND CANDIDATES', 'de')).toBe('GPU-Backend-Kandidaten')
    expect(localizeTui('BACKEND │ STATE │ DEVICE / RESULT', 'de')).toBe('Backend │ STATUS │ GERÄT / ERGEBNIS')
    expect(localizeTui('Ctrl+B Back Ctrl+L Logs Esc Close TUI Ctrl+V Language', 'es')).toBe('Ctrl+B Atrás Ctrl+L Registros Esc Cerrar TUI Ctrl+V Idioma')
    for (const language of ['de', 'es', 'fr', 'zh'] as const) {
      expect(localizeTui('Ctrl+B Back Ctrl+L Logs Esc Close TUI Ctrl+V Language', language)).not.toContain('Ctrl+L Logs')
    }
  })
})
