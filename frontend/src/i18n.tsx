import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { fetchLanguagePreference, saveLanguagePreference } from './api'

export const languages = [
  { code: 'ru', name: 'Русский', flag: '🇷🇺' },
  { code: 'en', name: 'English', flag: '🇬🇧' },
  { code: 'de', name: 'Deutsch', flag: '🇩🇪' },
  { code: 'es', name: 'Español', flag: '🇪🇸' },
  { code: 'fr', name: 'Français', flag: '🇫🇷' },
  { code: 'zh', name: '中文', flag: '🇨🇳' },
] as const
export type Language = typeof languages[number]['code']

export const translations: Record<Exclude<Language, 'ru'>, Record<string, string>> = {
  en: {
    'Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.':'Checks LUPINE for NVIDIA and llama.cpp RPC for compatible GPUs.',
    'GPU sharing unavailable.':'No compatible GPU backend detected.','Предварительная проверка; готовность подтверждается запуском backend.':'Preflight only; backend readiness is confirmed when services start.','Обнаружен кандидат':'Candidate detected','Недоступен':'Unavailable',
    'Текущий виртуальный диск выше безопасного лимита':'The current virtual disk exceeds the safe host limit',
    'Заблокировано':'Locked',
    'Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.':'Disk growth is disabled: the image already exceeds the host storage budget, and shrinking the encrypted disk is unsafe. Heavy writes from the VM could fill the host disk.',
    'Виртуальный размер образа':'Virtual image size',
    'Физически занято на хосте':'Space currently used on host',
    'Свободно':'Free',
    'Безопасный предел по текущему месту':'Safe limit from current host space',
    'Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.':'The VM image is already larger than 10 GB; shrinking it is not supported.',
    'Настройка узла':'Node setup','Выберите ресурсы для запуска виртуальной машины.':'Choose resources for the virtual machine.',
    'Запуск узла':'Starting node','Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.':'Preparing the virtual machine and waiting for the HighNet service.',
    'Узел работает':'Node is running','Состояние виртуальной машины и подключение устройства.':'Virtual machine status and device connection.',
    'Проверяем состояние узла…':'Checking node status…','Ограничения хоста':'Host limits','Доступно для VM':'Available for VM',
    'Оперативная память':'Memory','Ядра CPU':'CPU cores','Размер диска':'Disk size','Ресурсы виртуальной машины':'Virtual machine resources',
    'Настройте выделенные ресурсы перед запуском':'Configure allocated resources before starting','Параметры запуска':'Startup options',
    'Запускать VM при входе в систему':'Start VM when you sign in','Автозапуск через службу пользователя systemd':'Per-user systemd unit',
    'Запустить VM':'Start VM','Запуск…':'Starting…','VM запущена':'VM is running','РАБОТАЕТ':'RUNNING','ОСТАНОВЛЕНА':'STOPPED','Стоп':'Stop',
    'Остановить узел?':'Stop this node?','Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.':'The virtual machine will be stopped. Any unfinished operations inside it may be interrupted.','Отмена':'Cancel','Остановить узел':'Stop node',
    'Подключение машины':'Device connection','QR-код и ссылка для Telegram':'QR code and Telegram link','Показать QR':'Show QR',
    'Отсканируйте QR-код, чтобы подключить устройство в приложении.':'Scan the QR code to connect the device in the app.',
    'Открыть Telegram':'Open Telegram','Индексы производительности':'Performance indices','Входящая сеть':'Download','Исходящая сеть':'Upload',
    'Диск':'Disk','Подключено':'Connected','Не подключено':'Not connected','доступен':'available','недоступен':'unavailable',
    'Запуск VM':'Starting VM','Ожидаем готовность VM...':'Waiting for VM…','Ожидаем сервис на проброшенном порту 3004…':'Waiting for the service on forwarded port 3004…',
    'Лог запуска':'Startup log','Ожидание сообщений от запуска VM…':'Waiting for VM startup messages…','Мы пришлём уведомление, когда всё будет готово.':'We’ll notify you when everything is ready.',
    'Выберите язык':'Choose language','Авто':'Auto','Устройство':'Device','Память':'Memory',
    'Гипервизор и виртуальный диск':'Hypervisor and virtual disk','Проверка сервиса':'Service check','Ожидание API HighNet':'Waiting for HighNet API',
    'сек':'sec','Запуск...':'Starting...','qemu-img не найден — изменение диска отключено':'qemu-img not found — disk resizing is disabled',
    'Не удалось изменить автозапуск':'Could not change autostart','Ошибка запуска':'Startup error','✗ Авторизация HighNet: ':'✗ HighNet authorization: ',
    'Не удалось остановить VM':'Could not stop VM','Не удалось связаться с локальным сервером':'Could not connect to the local server',
    'всего':'total','свободно':'free','Дисковый I/O':'Disk I/O',
    'Загрузка настроек узла':'Loading node settings','Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.':'The startup timed out. Check that the VM and the HighNet app are running.',
    'Время ожидания запуска виртуальной машины':'Virtual machine startup timeout','VM запущена и готова к работе.':'The VM has started and is ready to use.','VM остановилась до завершения запуска.':'The VM stopped before startup completed.','Проверьте причину ошибки ниже.':'See the error details below.','Причина ошибки':'Error details','Вернуться к настройке':'Back to setup',
    'Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.':'The service on port 3004 is not responding. Check that the VM app is running and listening on 0.0.0.0:3004.',
    'VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.':'The VM answered but denied the status request (401/403). Check the guest service API key.',
    'Настраиваем диск...':'Preparing disk...','✓ Диск готов':'✓ Disk is ready','✗ Диск: ':'✗ Disk: ',
    'Запускаем QEMU...':'Starting QEMU...','✗ QEMU не запустился':'✗ QEMU failed to start','✓ QEMU запущен':'✓ QEMU started',
    'VM запущена через QEMU user-mode NAT':'VM started using QEMU user-mode NAT',
    'Ошибка диска':'Disk error','Шеринг GPU':'GPU sharing',
    'Запускает встроенный llama.cpp RPC на хосте и открывает его только для VM.':'Starts the bundled llama.cpp RPC server on the host and makes it available only to the VM.','Запускает LUPINE Server на Windows и предоставляет CUDA гостевой VM через виртуальную сеть QEMU.':'Runs the native Windows LUPINE Server and exposes CUDA to the guest over QEMU virtual networking.','GPU RPC backend':'GPU RPC backend','LUPINE (Windows native)':'LUPINE (native Windows)','llama.cpp RPC (legacy)':'llama.cpp RPC (legacy)','Гостевой клиент подключается к 10.0.2.2:14833 через SLIRP.':'The guest client connects to 10.0.2.2:14833 over SLIRP.','Оставлено для совместимости со старой конфигурацией VM.':'Kept for compatibility with existing VM configurations.','LUPINE Server готов':'LUPINE Server ready','Клиент VM подключён':'VM client connected','Ожидаем подключения LUPINE Client в VM':'Waiting for the LUPINE client inside the VM',
    'Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.':'Uses CUDA on NVIDIA or Vulkan on compatible GPUs.',
    'На хосте могут использоваться дополнительные RAM и место на диске.':'This may use additional RAM and disk space on the host.',
    'Запускаем встроенный llama.cpp RPC-сервер...':'Starting the bundled llama.cpp RPC server...',
    '✓ RPC-сервер GPU запущен':'✓ GPU RPC server ready',
    'RPC-адрес для VM: 127.0.0.1:50054':'VM RPC endpoint: 127.0.0.1:50054','✗ Шеринг GPU: ':'✗ GPU sharing: ',
    'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.',
    'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.',
    'The bundled llama.cpp Vulkan backend could not enumerate a GPU.':'The bundled llama.cpp Vulkan backend could not enumerate a GPU.',
    'The bundled llama.cpp RPC server is missing.':'The bundled llama.cpp RPC server is missing.',
    'Local RPC port 50052 is already in use.':'Local RPC port 50052 is already in use.',
    'llama.cpp RPC server did not start listening within 30 seconds.':'llama.cpp RPC server did not start listening within 30 seconds.',
    'Шеринг GPU активен':'GPU sharing is active','RPC-адрес внутри VM':'RPC address inside the VM'
  },
  de: {
    'Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.':'Prüft LUPINE für NVIDIA und llama.cpp RPC für kompatible GPUs.',
    'GPU sharing unavailable.':'GPU-Freigabe nicht verfügbar.','Предварительная проверка; готовность подтверждается запуском backend.':'Vorprüfung; die Bereitschaft wird beim Start des Backends bestätigt.','Обнаружен кандидат':'Kandidat erkannt','Недоступен':'Nicht verfügbar',
    'Текущий виртуальный диск выше безопасного лимита':'Die virtuelle Festplatte überschreitet das sichere Host-Limit',
    'Заблокировано':'Gesperrt',
    'Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.':'Die Erweiterung ist deaktiviert: Das Image überschreitet bereits das Host-Speicherbudget und die verschlüsselte Festplatte kann nicht sicher verkleinert werden. Viele Schreibvorgänge der VM können den Host-Datenträger füllen.',
    'Виртуальный размер образа':'Virtuelle Imagegröße',
    'Физически занято на хосте':'Auf dem Host belegt',
    'Свободно':'Frei',
    'Безопасный предел по текущему месту':'Sicheres Limit anhand des verfügbaren Host-Speichers',
    'Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.':'Das VM-Image ist bereits größer als 10 GB und kann nicht verkleinert werden.',
    'Настройка узла':'Knoten einrichten','Выберите ресурсы для запуска виртуальной машины.':'Wählen Sie Ressourcen für die virtuelle Maschine.','Запуск узла':'Knoten wird gestartet',
    'Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.':'Virtuelle Maschine wird vorbereitet; wir warten auf den HighNet-Dienst.','Узел работает':'Knoten läuft',
    'Состояние виртуальной машины и подключение устройства.':'Status der virtuellen Maschine und Geräteverbindung.','Проверяем состояние узла…':'Knotenstatus wird geprüft…',
    'Ограничения хоста':'Host-Limits','Доступно для VM':'Für VM verfügbar','Оперативная память':'Arbeitsspeicher','Ядра CPU':'CPU-Kerne','Размер диска':'Festplattengröße',
    'Ресурсы виртуальной машины':'Ressourcen der virtuellen Maschine','Настройте выделенные ресурсы перед запуском':'Zugewiesene Ressourcen vor dem Start konfigurieren',
    'Параметры запуска':'Starteinstellungen','Запускать VM при входе в систему':'VM bei der Anmeldung starten',
    'Автозапуск через службу пользователя systemd':'systemd-Benutzerdienst','Запустить VM':'VM starten',
    'Запуск…':'Wird gestartet…','VM запущена':'VM läuft','РАБОТАЕТ':'LÄUFT','ОСТАНОВЛЕНА':'GESTOPPT','Стоп':'Stopp',
    'Остановить узел?':'Knoten stoppen?','Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.':'Die virtuelle Maschine wird gestoppt. Laufende Vorgänge in der VM können unterbrochen werden.','Отмена':'Abbrechen','Остановить узел':'Knoten stoppen',
    'Подключение машины':'Geräteverbindung','QR-код и ссылка для Telegram':'QR-Code und Telegram-Link','Показать QR':'QR anzeigen',
    'Отсканируйте QR-код, чтобы подключить устройство в приложении.':'Scannen Sie den QR-Code, um das Gerät in der App zu verbinden.',
    'Открыть Telegram':'Telegram öffnen','Индексы производительности':'Leistungsindizes','Входящая сеть':'Download','Исходящая сеть':'Upload',
    'Диск':'Festplatte','Подключено':'Verbunden','Не подключено':'Nicht verbunden','доступен':'verfügbar','недоступен':'nicht verfügbar',
    'Запуск VM':'VM wird gestartet','Ожидаем готовность VM...':'Warten auf VM…','Ожидаем сервис на проброшенном порту 3004…':'Warten auf Dienst am weitergeleiteten Port 3004…',
    'Лог запуска':'Startprotokoll','Ожидание сообщений от запуска VM…':'Warten auf VM-Startmeldungen…','Мы пришлём уведомление, когда всё будет готово.':'Wir benachrichtigen Sie, sobald alles bereit ist.',
    'Выберите язык':'Sprache wählen','Авто':'Auto','Устройство':'Gerät','Память':'Speicher','Гипервизор и виртуальный диск':'Hypervisor und virtuelle Festplatte',
    'Проверка сервиса':'Dienstprüfung','Ожидание API HighNet':'Warten auf HighNet-API','сек':'Sek.','Запуск...':'Wird gestartet...',
    'qemu-img не найден — изменение диска отключено':'qemu-img nicht gefunden – Festplattenänderung deaktiviert','Не удалось изменить автозапуск':'Autostart konnte nicht geändert werden',
    'Ошибка запуска':'Startfehler','✗ Авторизация HighNet: ':'✗ HighNet-Autorisierung: ','Не удалось остановить VM':'VM konnte nicht gestoppt werden','Не удалось связаться с локальным сервером':'Verbindung zum lokalen Server fehlgeschlagen',
    'всего':'gesamt','свободно':'frei','Дисковый I/O':'Festplatten-I/O','Загрузка настроек узла':'Knoteneinstellungen werden geladen',
    'Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.':'Zeitüberschreitung beim Start. Prüfen Sie, ob VM und HighNet-App laufen.',
    'Время ожидания запуска виртуальной машины':'Zeitlimit für den Start der virtuellen Maschine','VM запущена и готова к работе.':'Die VM wurde gestartet und ist einsatzbereit.','VM остановилась до завершения запуска.':'Die VM wurde vor Abschluss des Starts beendet.','Проверьте причину ошибки ниже.':'Siehe Fehlerdetails unten.','Причина ошибки':'Fehlerdetails','Вернуться к настройке':'Zurück zur Konfiguration',
    'Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.':'Dienst auf Port 3004 antwortet nicht. Prüfen Sie, ob die VM-App läuft und auf 0.0.0.0:3004 lauscht.',
    'VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.':'Die VM hat geantwortet, aber die Statusanfrage abgelehnt (401/403). Prüfen Sie den API-Schlüssel des Gastdienstes.',
    'Настраиваем диск...':'Festplatte wird vorbereitet…','✓ Диск готов':'✓ Festplatte bereit','✗ Диск: ':'✗ Festplatte: ',
    'Запускаем QEMU...':'QEMU wird gestartet…','✗ QEMU не запустился':'✗ QEMU konnte nicht gestartet werden','✓ QEMU запущен':'✓ QEMU gestartet',
    'VM запущена через QEMU user-mode NAT':'VM über QEMU User-Mode-NAT gestartet',
    'Ошибка диска':'Festplattenfehler','Шеринг GPU':'GPU-Freigabe',
    'Запускает встроенный llama.cpp RPC на хосте и открывает его только для VM.':'Startet den integrierten llama.cpp-RPC-Server auf dem Host und stellt ihn nur der VM bereit.','Запускает LUPINE Server на Windows и предоставляет CUDA гостевой VM через виртуальную сеть QEMU.':'Startet den nativen LUPINE-Server unter Windows und stellt CUDA über das QEMU-Netzwerk für die VM bereit.','GPU RPC backend':'GPU-RPC-Backend','LUPINE (Windows native)':'LUPINE (nativ für Windows)','llama.cpp RPC (legacy)':'llama.cpp RPC (Legacy)','Гостевой клиент подключается к 10.0.2.2:14833 через SLIRP.':'Der Gast verbindet sich über SLIRP mit 10.0.2.2:14833.','Оставлено для совместимости со старой конфигурацией VM.':'Für die Kompatibilität mit bestehenden VM-Konfigurationen beibehalten.','LUPINE Server готов':'LUPINE-Server bereit','Клиент VM подключён':'VM-Client verbunden','Ожидаем подключения LUPINE Client в VM':'Warte auf LUPINE-Client in der VM',
    'Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.':'Verwendet CUDA auf NVIDIA oder Vulkan auf kompatiblen GPUs.',
    'На хосте могут использоваться дополнительные RAM и место на диске.':'Dies kann zusätzlichen Arbeitsspeicher und Festplattenspeicher auf dem Host beanspruchen.',
    'Запускаем встроенный llama.cpp RPC-сервер...':'Integrierter llama.cpp-RPC-Server wird gestartet…',
    '✓ RPC-сервер GPU запущен':'✓ GPU-RPC-Server bereit',
    'RPC-адрес для VM: 127.0.0.1:50054':'VM-RPC-Adresse: 127.0.0.1:50054','✗ Шеринг GPU: ':'✗ GPU-Freigabe: ',
    'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'Keine kompatible Vulkan-GPU gefunden. Aktualisieren Sie den Grafiktreiber oder verwenden Sie eine unterstützte GPU.',
    'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'Keine kompatible CUDA- oder Vulkan-GPU gefunden. Aktualisieren Sie den Grafiktreiber oder verwenden Sie eine unterstützte GPU.',
    'The bundled llama.cpp Vulkan backend could not enumerate a GPU.':'Das integrierte llama.cpp-Vulkan-Backend konnte keine GPU erkennen.',
    'The bundled llama.cpp RPC server is missing.':'Der integrierte llama.cpp-RPC-Server fehlt.',
    'Local RPC port 50052 is already in use.':'Der lokale RPC-Port 50052 wird bereits verwendet.',
    'llama.cpp RPC server did not start listening within 30 seconds.':'Der llama.cpp-RPC-Server hat innerhalb von 30 Sekunden nicht auf Verbindungen gewartet.',
    'Шеринг GPU активен':'GPU-Freigabe aktiv','RPC-адрес внутри VM':'RPC-Adresse innerhalb der VM'
  },
  es: {
    'Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.':'Comprueba LUPINE para NVIDIA y llama.cpp RPC para GPU compatibles.',
    'GPU sharing unavailable.':'Uso compartido de GPU no disponible.','Предварительная проверка; готовность подтверждается запуском backend.':'Comprobación previa; la disponibilidad se confirma al iniciar el backend.','Обнаружен кандидат':'Candidato detectado','Недоступен':'No disponible',
    'Текущий виртуальный диск выше безопасного лимита':'El disco virtual actual supera el límite seguro del host',
    'Заблокировано':'Bloqueado',
    'Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.':'Se desactivó la ampliación: la imagen ya supera el espacio disponible y no se puede reducir el disco cifrado de forma segura. Muchas escrituras de la VM podrían llenar el disco del host.',
    'Виртуальный размер образа':'Tamaño virtual de la imagen',
    'Физически занято на хосте':'Espacio usado en el host',
    'Свободно':'Libre',
    'Безопасный предел по текущему месту':'Límite seguro según el espacio disponible',
    'Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.':'La imagen de la VM ya supera los 10 GB; no se puede reducir.',
    'Настройка узла':'Configurar nodo','Выберите ресурсы для запуска виртуальной машины.':'Elige recursos para la máquina virtual.','Запуск узла':'Iniciando nodo',
    'Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.':'Preparando la máquina virtual y esperando al servicio HighNet.','Узел работает':'Nodo en ejecución',
    'Состояние виртуальной машины и подключение устройства.':'Estado de la máquina virtual y conexión del dispositivo.','Проверяем состояние узла…':'Comprobando el estado del nodo…',
    'Ограничения хоста':'Límites del host','Доступно для VM':'Disponible para VM','Оперативная память':'Memoria','Ядра CPU':'Núcleos de CPU','Размер диска':'Tamaño del disco',
    'Ресурсы виртуальной машины':'Recursos de la máquina virtual','Настройте выделенные ресурсы перед запуском':'Configura los recursos asignados antes de iniciar',
    'Параметры запуска':'Opciones de inicio','Запускать VM при входе в систему':'Iniciar VM al iniciar sesión',
    'Автозапуск через службу пользователя systemd':'Servicio systemd del usuario','Запустить VM':'Iniciar VM',
    'Запуск…':'Iniciando…','VM запущена':'VM en ejecución','РАБОТАЕТ':'EN EJECUCIÓN','ОСТАНОВЛЕНА':'DETENIDA','Стоп':'Detener',
    'Остановить узел?':'¿Detener este nodo?','Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.':'La máquina virtual se detendrá. Las operaciones sin terminar pueden interrumpirse.','Отмена':'Cancelar','Остановить узел':'Detener nodo',
    'Подключение машины':'Conexión del dispositivo','QR-код и ссылка для Telegram':'Código QR y enlace de Telegram','Показать QR':'Mostrar QR',
    'Отсканируйте QR-код, чтобы подключить устройство в приложении.':'Escanea el código QR para conectar el dispositivo en la aplicación.',
    'Открыть Telegram':'Abrir Telegram','Индексы производительности':'Índices de rendimiento','Входящая сеть':'Descarga','Исходящая сеть':'Subida',
    'Диск':'Disco','Подключено':'Conectado','Не подключено':'No conectado','доступен':'disponible','недоступен':'no disponible',
    'Запуск VM':'Iniciando VM','Ожидаем готовность VM...':'Esperando a la VM…','Ожидаем сервис на проброшенном порту 3004…':'Esperando el servicio en el puerto reenviado 3004…',
    'Лог запуска':'Registro de inicio','Ожидание сообщений от запуска VM…':'Esperando mensajes de inicio de la VM…','Мы пришлём уведомление, когда всё будет готово.':'Te avisaremos cuando todo esté listo.',
    'Выберите язык':'Seleccionar idioma','Авто':'Auto','Устройство':'Dispositivo','Память':'Memoria','Гипервизор и виртуальный диск':'Hipervisor y disco virtual',
    'Проверка сервиса':'Comprobando servicio','Ожидание API HighNet':'Esperando la API de HighNet','сек':'s','Запуск...':'Iniciando...',
    'qemu-img не найден — изменение диска отключено':'qemu-img no encontrado: cambio de disco desactivado','Не удалось изменить автозапуск':'No se pudo cambiar el inicio automático',
    'Ошибка запуска':'Error de inicio','✗ Авторизация HighNet: ':'✗ Autorización HighNet: ','Не удалось остановить VM':'No se pudo detener la VM','Не удалось связаться с локальным сервером':'No se pudo conectar con el servidor local',
    'всего':'en total','свободно':'libres','Дисковый I/O':'E/S de disco','Загрузка настроек узла':'Cargando configuración del nodo',
    'Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.':'Se agotó el tiempo de inicio. Comprueba que la VM y la aplicación HighNet estén en ejecución.',
    'Время ожидания запуска виртуальной машины':'Tiempo de espera de inicio de la máquina virtual','VM запущена и готова.':'La VM se ha iniciado y está lista.','VM остановилась до завершения запуска.':'La VM se detuvo antes de completar el inicio.','Проверьте причину ошибки ниже.':'Consulta los detalles del error a continuación.','Причина ошибки':'Detalles del error','Вернуться к настройке':'Volver a la configuración',
    'Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.':'El servicio del puerto 3004 no responde. Comprueba que la aplicación de la VM esté activa y escuche en 0.0.0.0:3004.',
    'VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.':'La VM respondió, pero rechazó la consulta de estado (401/403). Comprueba la clave API del servicio invitado.',
    'Настраиваем диск...':'Preparando disco…','✓ Диск готов':'✓ Disco listo','✗ Диск: ':'✗ Disco: ',
    'Запускаем QEMU...':'Iniciando QEMU…','✗ QEMU не запустился':'✗ No se pudo iniciar QEMU','✓ QEMU запущен':'✓ QEMU iniciado',
    'VM запущена через QEMU user-mode NAT':'VM iniciada con QEMU user-mode NAT',
    'Ошибка диска':'Error de disco','Шеринг GPU':'Compartir GPU',
    'Запускает встроенный llama.cpp RPC на хосте и открывает его только для VM.':'Inicia el servidor RPC de llama.cpp incluido en el host y solo lo habilita para la VM.','Запускает LUPINE Server на Windows и предоставляет CUDA гостевой VM через виртуальную сеть QEMU.':'Inicia el servidor nativo LUPINE en Windows y proporciona CUDA a la VM mediante la red virtual de QEMU.','GPU RPC backend':'Backend de GPU RPC','LUPINE (Windows native)':'LUPINE (nativo de Windows)','llama.cpp RPC (legacy)':'llama.cpp RPC (heredado)','Гостевой клиент подключается к 10.0.2.2:14833 через SLIRP.':'El cliente invitado se conecta a 10.0.2.2:14833 mediante SLIRP.','Оставлено для совместимости со старой конфигурацией VM.':'Se conserva por compatibilidad con configuraciones de VM anteriores.','LUPINE Server готов':'Servidor LUPINE listo','Клиент VM подключён':'Cliente de VM conectado','Ожидаем подключения LUPINE Client в VM':'Esperando al cliente LUPINE dentro de la VM',
    'Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.':'Usa CUDA en NVIDIA o Vulkan en GPU compatibles.',
    'На хосте могут использоваться дополнительные RAM и место на диске.':'Puede utilizar memoria RAM y espacio en disco adicionales en el host.',
    'Запускаем встроенный llama.cpp RPC-сервер...':'Iniciando el servidor RPC de llama.cpp incluido…',
    '✓ RPC-сервер GPU запущен':'✓ Servidor RPC de GPU listo',
    'RPC-адрес для VM: 127.0.0.1:50054':'Dirección RPC para la VM: 127.0.0.1:50054','✗ Шеринг GPU: ':'✗ Error al compartir GPU: ',
    'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'No se encontró una GPU Vulkan compatible. Actualiza el controlador o usa una GPU compatible.',
    'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'No se encontró una GPU CUDA o Vulkan compatible. Actualiza el controlador o usa una GPU compatible.',
    'The bundled llama.cpp Vulkan backend could not enumerate a GPU.':'El backend Vulkan incluido de llama.cpp no pudo detectar una GPU.',
    'The bundled llama.cpp RPC server is missing.':'Falta el servidor RPC de llama.cpp incluido.',
    'Local RPC port 50052 is already in use.':'El puerto RPC local 50052 ya está en uso.',
    'llama.cpp RPC server did not start listening within 30 seconds.':'El servidor RPC de llama.cpp no empezó a escuchar en 30 segundos.',
    'Шеринг GPU активен':'Compartir GPU está activo','RPC-адрес внутри VM':'Dirección RPC dentro de la VM'
  },
  fr: {
    'Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.':'Vérifie LUPINE pour NVIDIA et llama.cpp RPC pour les GPU compatibles.',
    'GPU sharing unavailable.':'Partage GPU indisponible.','Предварительная проверка; готовность подтверждается запуском backend.':'Vérification préalable ; la disponibilité est confirmée au démarrage du backend.','Обнаружен кандидат':'Candidat détecté','Недоступен':'Indisponible',
    'Текущий виртуальный диск выше безопасного лимита':'Le disque virtuel actuel dépasse la limite sûre de l’hôte',
    'Заблокировано':'Verrouillé',
    'Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.':'L’extension est désactivée : l’image dépasse déjà l’espace disponible sur l’hôte et le disque chiffré ne peut pas être réduit sans risque. Des écritures importantes de la VM pourraient saturer le disque hôte.',
    'Виртуальный размер образа':'Taille virtuelle de l’image',
    'Физически занято на хосте':'Espace utilisé sur l’hôte',
    'Свободно':'Libre',
    'Безопасный предел по текущему месту':'Limite sûre selon l’espace disponible',
    'Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.':'L’image de la VM dépasse déjà 10 Go et ne peut pas être réduite.',
    'Настройка узла':'Configuration du nœud','Выберите ресурсы для запуска виртуальной машины.':'Choisissez les ressources de la machine virtuelle.','Запуск узла':'Démarrage du nœud',
    'Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.':'Préparation de la machine virtuelle et attente du service HighNet.','Узел работает':'Le nœud fonctionne',
    'Состояние виртуальной машины и подключение устройства.':'État de la machine virtuelle et connexion de l’appareil.','Проверяем состояние узла…':'Vérification de l’état du nœud…',
    'Ограничения хоста':'Limites de l’hôte','Доступно для VM':'Disponible pour la VM','Оперативная память':'Mémoire','Ядра CPU':'Cœurs CPU','Размер диска':'Taille du disque',
    'Ресурсы виртуальной машины':'Ressources de la machine virtuelle','Настройте выделенные ресурсы перед запуском':'Configurez les ressources avant le démarrage',
    'Параметры запуска':'Options de démarrage','Запускать VM при входе в систему':'Démarrer la VM à la connexion',
    'Автозапуск через службу пользователя systemd':'Service systemd utilisateur','Запустить VM':'Démarrer la VM',
    'Запуск…':'Démarrage…','VM запущена':'La VM fonctionne','РАБОТАЕТ':'EN MARCHE','ОСТАНОВЛЕНА':'ARRÊTÉE','Стоп':'Arrêter',
    'Остановить узел?':'Arrêter ce nœud ?','Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.':'La machine virtuelle va s’arrêter. Les opérations en cours peuvent être interrompues.','Отмена':'Annuler','Остановить узел':'Arrêter le nœud',
    'Подключение машины':'Connexion de l’appareil','QR-код и ссылка для Telegram':'Code QR et lien Telegram','Показать QR':'Afficher le QR',
    'Отсканируйте QR-код, чтобы подключить устройство в приложении.':'Scannez le code QR pour connecter l’appareil dans l’application.',
    'Открыть Telegram':'Ouvrir Telegram','Индексы производительности':'Indices de performance','Входящая сеть':'Téléchargement','Исходящая сеть':'Envoi',
    'Диск':'Disque','Подключено':'Connecté','Не подключено':'Non connecté','доступен':'disponible','недоступен':'indisponible',
    'Запуск VM':'Démarrage de la VM','Ожидаем готовность VM...':'En attente de la VM…','Ожидаем сервис на проброшенном порту 3004…':'En attente du service sur le port transféré 3004…',
    'Лог запуска':'Journal de démarrage','Ожидание сообщений от запуска VM…':'En attente des messages de démarrage…','Мы пришлём уведомление, когда всё будет готово.':'Nous vous informerons dès que tout sera prêt.',
    'Выберите язык':'Choisir la langue','Авто':'Auto','Устройство':'Appareil','Память':'Mémoire','Гипервизор и виртуальный диск':'Hyperviseur et disque virtuel',
    'Проверка сервиса':'Vérification du service','Ожидание API HighNet':'En attente de l’API HighNet','сек':'s','Запуск...':'Démarrage…',
    'qemu-img не найден — изменение диска отключено':'qemu-img introuvable — redimensionnement désactivé','Не удалось изменить автозапуск':'Impossible de modifier le démarrage automatique',
    'Ошибка запуска':'Erreur de démarrage','✗ Авторизация HighNet: ':'✗ Autorisation HighNet : ','Не удалось остановить VM':'Impossible d’arrêter la VM','Не удалось связаться с локальным сервером':'Impossible de joindre le serveur local',
    'всего':'au total','свободно':'libres','Дисковый I/O':'E/S disque','Загрузка настроек узла':'Chargement de la configuration du nœud',
    'Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.':'Délai de démarrage dépassé. Vérifiez que la VM et l’application HighNet sont en cours d’exécution.',
    'Время ожидания запуска виртуальной машины':'Délai de démarrage de la machine virtuelle','VM запущена и готова к работе.':'La VM a démarré et est prête à être utilisée.','VM остановилась до завершения запуска.':'La VM s’est arrêtée avant la fin du démarrage.','Проверьте причину ошибки ниже.':'Consultez les détails de l’erreur ci-dessous.','Причина ошибки':'Détails de l’erreur','Вернуться к настройке':'Retour aux paramètres',
    'Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.':'Le service sur le port 3004 ne répond pas. Vérifiez que l’application VM fonctionne et écoute sur 0.0.0.0:3004.',
    'VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.':'La VM a répondu, mais a refusé la demande de statut (401/403). Vérifiez la clé API du service invité.',
    'Настраиваем диск...':'Préparation du disque…','✓ Диск готов':'✓ Disque prêt','✗ Диск: ':'✗ Disque : ',
    'Запускаем QEMU...':'Démarrage de QEMU…','✗ QEMU не запустился':'✗ Échec du démarrage de QEMU','✓ QEMU запущен':'✓ QEMU démarré',
    'VM запущена через QEMU user-mode NAT':'VM démarrée avec QEMU user-mode NAT',
    'Ошибка диска':'Erreur de disque','Шеринг GPU':'Partage du GPU',
    'Запускает встроенный llama.cpp RPC на хосте и открывает его только для VM.':'Lance le serveur RPC llama.cpp intégré sur l’hôte et le rend accessible uniquement à la VM.','Запускает LUPINE Server на Windows и предоставляет CUDA гостевой VM через виртуальную сеть QEMU.':'Lance le serveur LUPINE natif sous Windows et fournit CUDA à la VM via le réseau virtuel QEMU.','GPU RPC backend':'Backend RPC GPU','LUPINE (Windows native)':'LUPINE (natif Windows)','llama.cpp RPC (legacy)':'llama.cpp RPC (ancien)','Гостевой клиент подключается к 10.0.2.2:14833 через SLIRP.':'Le client invité se connecte à 10.0.2.2:14833 via SLIRP.','Оставлено для совместимости со старой конфигурацией VM.':'Conservé pour la compatibilité avec les configurations VM existantes.','LUPINE Server готов':'Serveur LUPINE prêt','Клиент VM подключён':'Client VM connecté','Ожидаем подключения LUPINE Client в VM':'En attente du client LUPINE dans la VM',
    'Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.':'Utilise CUDA sur NVIDIA ou Vulkan sur les GPU compatibles.',
    'На хосте могут использоваться дополнительные RAM и место на диске.':'Cela peut utiliser davantage de RAM et d’espace disque sur l’hôte.',
    'Запускаем встроенный llama.cpp RPC-сервер...':'Démarrage du serveur RPC llama.cpp intégré…',
    '✓ RPC-сервер GPU запущен':'✓ Serveur RPC GPU prêt',
    'RPC-адрес для VM: 127.0.0.1:50054':'Adresse RPC de la VM : 127.0.0.1:50054','✗ Шеринг GPU: ':'✗ Échec du partage GPU : ',
    'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'Aucun GPU Vulkan compatible trouvé. Mettez à jour le pilote ou utilisez un GPU pris en charge.',
    'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'Aucun GPU CUDA ou Vulkan compatible trouvé. Mettez à jour le pilote ou utilisez un GPU pris en charge.',
    'The bundled llama.cpp Vulkan backend could not enumerate a GPU.':'Le backend Vulkan llama.cpp intégré n’a pas détecté de GPU.',
    'The bundled llama.cpp RPC server is missing.':'Le serveur RPC llama.cpp intégré est manquant.',
    'Local RPC port 50052 is already in use.':'Le port RPC local 50052 est déjà utilisé.',
    'llama.cpp RPC server did not start listening within 30 seconds.':'Le serveur RPC llama.cpp n’a pas commencé à écouter dans les 30 secondes.',
    'Шеринг GPU активен':'Partage GPU actif','RPC-адрес внутри VM':'Adresse RPC dans la VM'
  },
  zh: {
    'Проверяет LUPINE для NVIDIA и llama.cpp RPC для совместимых GPU.':'为 NVIDIA 检查 LUPINE，并为兼容 GPU 检查 llama.cpp RPC。',
    'GPU sharing unavailable.':'GPU 共享不可用。','Предварительная проверка; готовность подтверждается запуском backend.':'此为预检；后端启动后才确认是否就绪。','Обнаружен кандидат':'已检测到候选后端','Недоступен':'不可用',
    'Текущий виртуальный диск выше безопасного лимита':'当前虚拟磁盘超过主机安全限制',
    'Заблокировано':'已锁定',
    'Увеличение отключено: образ уже превышает физический бюджет хоста, безопасно сжать зашифрованный диск нельзя. Если VM продолжит записывать большие объёмы данных, она может заполнить диск хоста.':'已禁用扩容：镜像已超过主机可用空间预算，无法安全缩小加密磁盘。虚拟机继续大量写入可能会占满主机磁盘。',
    'Виртуальный размер образа':'镜像虚拟大小',
    'Физически занято на хосте':'主机已占用空间',
    'Свободно':'可用',
    'Безопасный предел по текущему месту':'根据当前空间计算的安全上限',
    'Образ VM уже больше 10 GB; уменьшение его размера не поддерживается.':'虚拟机镜像已超过 10 GB，无法缩小。',
    'Настройка узла':'节点设置','Выберите ресурсы для запуска виртуальной машины.':'选择虚拟机运行所需的资源。','Запуск узла':'正在启动节点',
    'Подготавливаем виртуальную машину и ждём ответ сервиса HighNet.':'正在准备虚拟机并等待 HighNet 服务响应。','Узел работает':'节点运行中',
    'Состояние виртуальной машины и подключение устройства.':'虚拟机状态和设备连接。','Проверяем состояние узла…':'正在检查节点状态…',
    'Ограничения хоста':'主机限制','Доступно для VM':'虚拟机可用','Оперативная память':'内存','Ядра CPU':'CPU 核心','Размер диска':'磁盘大小',
    'Ресурсы виртуальной машины':'虚拟机资源','Настройте выделенные ресурсы перед запуском':'启动前配置分配的资源',
    'Параметры запуска':'启动选项','Запускать VM при входе в систему':'登录时启动虚拟机',
    'Автозапуск через службу пользователя systemd':'systemd 用户服务','Запустить VM':'启动虚拟机',
    'Запуск…':'正在启动…','VM запущена':'虚拟机运行中','РАБОТАЕТ':'运行中','ОСТАНОВЛЕНА':'已停止','Стоп':'停止',
    'Остановить узел?':'停止此节点？','Виртуальная машина будет остановлена. Незавершённые операции внутри VM могут быть прерваны.':'虚拟机将停止运行。正在进行的操作可能会中断。','Отмена':'取消','Остановить узел':'停止节点',
    'Подключение машины':'设备连接','QR-код и ссылка для Telegram':'二维码和 Telegram 链接','Показать QR':'显示二维码',
    'Отсканируйте QR-код, чтобы подключить устройство в приложении.':'扫描二维码，在应用中连接设备。',
    'Открыть Telegram':'打开 Telegram','Индексы производительности':'性能指标','Входящая сеть':'下载','Исходящая сеть':'上传',
    'Диск':'磁盘','Подключено':'已连接','Не подключено':'未连接','доступен':'可用','недоступен':'不可用',
    'Запуск VM':'正在启动虚拟机','Ожидаем готовность VM...':'正在等待虚拟机就绪…','Ожидаем сервис на проброшенном порту 3004…':'正在等待转发端口 3004 上的服务…',
    'Лог запуска':'启动日志','Ожидание сообщений от запуска VM…':'正在等待虚拟机启动消息…','Мы пришлём уведомление, когда всё будет готово.':'准备就绪后我们会通知你。',
    'Выберите язык':'选择语言','Авто':'自动','Устройство':'设备','Память':'内存','Гипервизор и виртуальный диск':'虚拟机监控程序和虚拟磁盘',
    'Проверка сервиса':'服务检查','Ожидание API HighNet':'正在等待 HighNet API','сек':'秒','Запуск...':'正在启动…',
    'qemu-img не найден — изменение диска отключено':'未找到 qemu-img，磁盘调整已禁用','Не удалось изменить автозапуск':'无法更改自动启动',
    'Ошибка запуска':'启动错误','✗ Авторизация HighNet: ':'✗ HighNet 授权失败：','Не удалось остановить VM':'无法停止虚拟机','Не удалось связаться с локальным сервером':'无法连接本地服务器',
    'всего':'总计','свободно':'空闲','Дисковый I/O':'磁盘 I/O','Загрузка настроек узла':'正在加载节点设置',
    'Время ожидания истекло. Проверьте, что VM и приложение HighNet запущены.':'启动超时。请检查虚拟机和 HighNet 应用是否正在运行。',
    'Время ожидания запуска виртуальной машины':'虚拟机启动超时','VM запущена и готова к работе.':'虚拟机已启动并准备就绪。','VM остановилась до завершения запуска.':'虚拟机在启动完成前停止。','Проверьте причину ошибки ниже.':'请查看下方的错误详情。','Причина ошибки':'错误详情','Вернуться к настройке':'返回设置',
    'Сервис на порту 3004 не отвечает. Проверьте, что приложение в VM запущено и слушает 0.0.0.0:3004.':'端口 3004 上的服务无响应。请检查虚拟机应用是否运行并监听 0.0.0.0:3004。',
    'VM ответила, но отклонила запрос статуса (401/403). Проверьте API-ключ гостевого сервиса.':'虚拟机已响应，但拒绝了状态请求（401/403）。请检查来宾服务 API 密钥。',
    'Настраиваем диск...':'正在准备磁盘…','✓ Диск готов':'✓ 磁盘已就绪','✗ Диск: ':'✗ 磁盘：',
    'Запускаем QEMU...':'正在启动 QEMU…','✗ QEMU не запустился':'✗ QEMU 启动失败','✓ QEMU запущен':'✓ QEMU 已启动',
    'VM запущена через QEMU user-mode NAT':'虚拟机已通过 QEMU user-mode NAT 启动',
    'Ошибка диска':'磁盘错误','Шеринг GPU':'GPU 共享',
    'Запускает встроенный llama.cpp RPC на хосте и открывает его только для VM.':'在主机上启动内置 llama.cpp RPC 服务，并仅向虚拟机开放。','Запускает LUPINE Server на Windows и предоставляет CUDA гостевой VM через виртуальную сеть QEMU.':'在 Windows 上原生运行 LUPINE Server，并通过 QEMU 虚拟网络向虚拟机提供 CUDA。','GPU RPC backend':'GPU RPC 后端','LUPINE (Windows native)':'LUPINE（原生 Windows）','llama.cpp RPC (legacy)':'llama.cpp RPC（旧版）','Гостевой клиент подключается к 10.0.2.2:14833 через SLIRP.':'来宾客户端通过 SLIRP 连接到 10.0.2.2:14833。','Оставлено для совместимости со старой конфигурацией VM.':'保留用于兼容现有虚拟机配置。','LUPINE Server готов':'LUPINE 服务器已就绪','Клиент VM подключён':'虚拟机客户端已连接','Ожидаем подключения LUPINE Client в VM':'正在等待虚拟机中的 LUPINE 客户端',
    'Использует CUDA на NVIDIA или Vulkan на совместимых видеокартах.':'NVIDIA 显卡使用 CUDA，兼容显卡使用 Vulkan。',
    'На хосте могут использоваться дополнительные RAM и место на диске.':'主机可能会额外占用内存和磁盘空间。',
    'Запускаем встроенный llama.cpp RPC-сервер...':'正在启动内置 llama.cpp RPC 服务…',
    '✓ RPC-сервер GPU запущен':'✓ GPU RPC 服务已就绪',
    'RPC-адрес для VM: 127.0.0.1:50054':'虚拟机 RPC 地址：127.0.0.1:50054','✗ Шеринг GPU: ':'✗ GPU 共享失败：',
    'No compatible Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'未找到兼容的 Vulkan GPU。请更新显卡驱动或使用受支持的显卡。',
    'No compatible CUDA or Vulkan GPU was found. Update the GPU driver or use a supported GPU.':'未找到兼容的 CUDA 或 Vulkan GPU。请更新显卡驱动或使用受支持的显卡。',
    'The bundled llama.cpp Vulkan backend could not enumerate a GPU.':'内置 llama.cpp Vulkan 后端无法检测显卡。',
    'The bundled llama.cpp RPC server is missing.':'缺少内置 llama.cpp RPC 服务。',
    'Local RPC port 50052 is already in use.':'本地 RPC 端口 50052 已被占用。',
    'llama.cpp RPC server did not start listening within 30 seconds.':'llama.cpp RPC 服务在 30 秒内未开始监听。',
    'Шеринг GPU активен':'GPU 共享已启用','RPC-адрес внутри VM':'虚拟机内的 RPC 地址'
  },
}

function detectLanguage(): Language {
  const systemLanguages = typeof navigator === 'undefined'
    ? []
    : [...(navigator.languages ?? []), navigator.language]
  for (const locale of systemLanguages) {
    const code = locale.toLowerCase().split(/[-_]/)[0]
    if (languages.some((item) => item.code === code)) return code as Language
  }
  return 'en'
}

type I18nValue = { language: Language; setLanguage: (language: Language | 'auto') => void; t: (text: string) => string }
const I18nContext = createContext<I18nValue | null>(null)

export function I18nProvider({ children }: { children: ReactNode }) {
  const userChangedLanguage = useRef(false)
  const [language, setLanguageState] = useState<Language>(() => {
    let saved: string | null = null
    try { saved = localStorage.getItem('highnet-language') } catch {}
    return saved === 'auto' || !saved ? detectLanguage() : (languages.find(x => x.code === saved)?.code ?? detectLanguage())
  })
  useEffect(() => {
    let cancelled = false
    void fetchLanguagePreference()
      .then((saved) => {
        if (cancelled || userChangedLanguage.current || !saved) return
        const valid = saved === 'auto' || languages.some((item) => item.code === saved)
        if (!valid) return
        const next = saved === 'auto' ? detectLanguage() : saved as Language
        setLanguageState(next)
        try { localStorage.setItem('highnet-language', saved) } catch {}
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [])
  const setLanguage = (next: Language | 'auto') => {
    userChangedLanguage.current = true
    try { localStorage.setItem('highnet-language', next) } catch {}
    setLanguageState(next === 'auto' ? detectLanguage() : next)
    void saveLanguagePreference(next).catch(() => {})
  }
  const value = useMemo(() => ({
    language, setLanguage,
    t: (text: string) => language === 'ru' ? text : (translations[language][text] ?? text),
  }), [language])
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n() {
  const value = useContext(I18nContext)
  if (!value) throw new Error('useI18n must be used inside I18nProvider')
  return value
}
