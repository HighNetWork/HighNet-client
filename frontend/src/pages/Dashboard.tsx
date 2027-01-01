import { lazy, Suspense, useState, useEffect, useRef } from 'react'
import { ConfigScreen } from './ConfigScreen'
import { LoadingScreen } from './LoadingScreen'
import { StatusScreen } from './StatusScreen'
import { fetchStatus, stopVM } from '../api'
import { Layout } from '../components/Layout'
import { useI18n } from '../i18n'

type Screen = 'boot' | 'config' | 'loading' | 'status'
const STARTUP_SPLASH_DURATION_MS = 5000
const Hyperspeed = lazy(() => import('../components/Hyperspeed'))

export function Dashboard() {
  const { t } = useI18n()
  const [screen, setScreen] = useState<Screen>('boot')
  const bootStartedAt = useRef(Date.now())

  useEffect(() => {
    const showScreen = (next: Screen) => {
      const visibleFor = Date.now() - bootStartedAt.current
      window.setTimeout(
        () => setScreen(next),
        Math.max(0, STARTUP_SPLASH_DURATION_MS - visibleFor),
      )
    }
    fetchStatus()
      .then((s) => {
        showScreen(s.running ? 'status' : 'config')
      })
      .catch(() => showScreen('config'))
  }, [])

  const handleStart = () => setScreen('loading')
  const handleLoadingDone = () => setScreen('status')
  const handleStopped = () => setScreen('config')

  const handleLoadingFailed = async () => {
    try {
      await stopVM()
    } catch {
      // сеть/бэкенд — всё равно возвращаем на конфиг
    }
    setScreen('config')
  }

  const screenCopy = {
    config: {
      title: 'Настройка узла',
      description: 'Выберите ресурсы для запуска виртуальной машины.',
    },
    loading: {
      title: 'Запуск узла',
      description: 'Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.',
    },
    status: {
      title: 'Узел работает',
      description: 'Состояние виртуальной машины и подключение устройства.',
    },
  }[screen === 'boot' ? 'config' : screen]

  const content =
    screen === 'config' ? (
      <ConfigScreen onStart={handleStart} onAlreadyRunning={() => setScreen('status')} />
    ) : screen === 'loading' ? (
      <LoadingScreen onDone={handleLoadingDone} onFailed={handleLoadingFailed} />
    ) : (
      <StatusScreen onStopped={handleStopped} />
    )

  if (screen === 'boot') {
    return (
      <main className="relative isolate flex min-h-screen items-end justify-center overflow-hidden px-6 pb-12">
        <img
          src="/highnet-loading-bg.png"
          alt=""
          aria-hidden="true"
          className="absolute inset-0 h-full w-full object-cover object-center"
        />
        <div className="relative z-10 flex items-center gap-3 text-white [text-shadow:0_2px_12px_rgba(0,0,0,0.9)]">
          <span className="h-5 w-5 animate-spin rounded-full border-2 border-white/40 border-t-white" />
          <span>
            <span className="block text-sm font-semibold">HighNet</span>
            <span className="mt-0.5 block text-xs">{t('Проверяем состояние узла…')}</span>
          </span>
        </div>
      </main>
    )
  }

  return (
    <div className="relative isolate min-h-screen">
      {screen === 'loading' && (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
          <Suspense fallback={null}>
            <Hyperspeed
              className="opacity-75"
              curve="winding"
              curvature={0.65}
              speed={0.65}
              boost={1.7}
              fov={104}
              boostFov={112}
              lanes={3}
              roadWidth={10}
              medianWidth={2}
              density={22}
              trailLength={0.8}
              lightSize={0.75}
              poles={12}
              dust={35}
              glow={0.4}
              reflections={0.18}
              roadOpacity={0.14}
              tailColors={['#b66aff', '#8f45d9', '#d59bff']}
              headColors={['#8a6cff', '#c58cff', '#eee1ff']}
              poleColors={['#8f5cff']}
              background="transparent"
              roadColor="#08080a"
              lineColor="#25252d"
              interactive={false}
              boosting={false}
              onBoostStart={undefined}
              onBoostEnd={undefined}
              style={{}}
            />
          </Suspense>
        </div>
      )}
      <Layout title={screenCopy.title} description={screenCopy.description}>
        <div key={screen} className="screen-transition relative z-10 min-h-full">
          {content}
        </div>
      </Layout>
    </div>
  )
}
