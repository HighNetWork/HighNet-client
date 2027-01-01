using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

internal sealed class BoundedStream : Stream
{
    private readonly Stream inner;
    private readonly long start;
    private readonly long length;
    private long position;

    public BoundedStream(Stream innerStream, long offset, long count)
    {
        inner = innerStream;
        start = offset;
        length = count;
        position = 0;
        inner.Position = start;
    }

    public override bool CanRead { get { return true; } }
    public override bool CanSeek { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override long Length { get { return length; } }
    public override long Position
    {
        get { return position; }
        set { Seek(value, SeekOrigin.Begin); }
    }

    public override int Read(byte[] buffer, int offset, int count)
    {
        long remaining = length - position;
        if (remaining <= 0) return 0;
        if (count > remaining) count = (int)Math.Min(Int32.MaxValue, remaining);
        inner.Position = start + position;
        int read = inner.Read(buffer, offset, count);
        position += read;
        return read;
    }

    public override long Seek(long offset, SeekOrigin origin)
    {
        long next;
        switch (origin)
        {
            case SeekOrigin.Begin: next = offset; break;
            case SeekOrigin.Current: next = position + offset; break;
            case SeekOrigin.End: next = length + offset; break;
            default: throw new ArgumentOutOfRangeException("origin");
        }
        if (next < 0 || next > length) throw new IOException("Archive seek is out of range");
        position = next;
        inner.Position = start + position;
        return position;
    }

    public override void Flush() { }
    public override void SetLength(long value) { throw new NotSupportedException(); }
    public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
}

internal static class HighNetBootstrapper
{
    private const string FooterMagic = "HNETPKG1";
    private const int FooterSize = 80;
    private const string ExpectedSignerThumbprint = "@@EXPECTED_SIGNER_THUMBPRINT@@";
    private const string RuntimeDirectoryName = "@@RUNTIME_DIRECTORY_NAME@@";
    private const string DefaultLaunchArgument = "@@DEFAULT_LAUNCH_ARGUMENT@@";
    private const bool IsTuiBuild = DefaultLaunchArgument == "--highnet-tui";
    private const string AppExeName = "start_vm.exe";
    private const string MutexName = "@@MUTEX_NAME@@";
    private static readonly Guid GenericVerifyV2 =
        new Guid("00AAC56B-CD44-11D0-8CC2-00C04FC295EE");

    [DllImport("kernel32.dll", EntryPoint = "CreateHardLinkW", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    private static extern bool CreateHardLink(string newFileName, string existingFileName, IntPtr securityAttributes);

    [DllImport("kernel32.dll", EntryPoint = "GetStdHandle", ExactSpelling = true, SetLastError = true)]
    private static extern IntPtr GetStdHandle(int standardHandle);

    [DllImport("kernel32.dll", EntryPoint = "GetConsoleMode", ExactSpelling = true, SetLastError = true)]
    private static extern bool GetConsoleMode(IntPtr consoleHandle, out uint mode);

    [DllImport("kernel32.dll", EntryPoint = "SetConsoleMode", ExactSpelling = true, SetLastError = true)]
    private static extern bool SetConsoleMode(IntPtr consoleHandle, uint mode);

    private static readonly string[] UiLanguages = { "ru", "en", "de", "es", "fr", "zh" };
    private static string uiLanguage = "en";

    private static readonly Dictionary<string, string> UiText = new Dictionary<string, string>
    {
        { "ru.starting", "Запуск..." },
        { "ru.signature", "Проверка подписи..." },
        { "ru.package", "Проверка пакета..." },
        { "ru.unpack", "Распаковка обновления..." },
        { "ru.launch", "Запуск HighNet..." },
        { "ru.alreadyRunning", "HighNet уже запущен." },
        { "ru.errorTitle", "Ошибка запуска HighNet" },
        { "ru.errorBody", "Не удалось запустить HighNet.\r\n\r\n" },

        { "en.starting", "Starting..." },
        { "en.signature", "Verifying signature..." },
        { "en.package", "Verifying package..." },
        { "en.unpack", "Unpacking update..." },
        { "en.launch", "Starting HighNet..." },
        { "en.alreadyRunning", "HighNet is already running." },
        { "en.errorTitle", "HighNet startup error" },
        { "en.errorBody", "HighNet could not start.\r\n\r\n" },

        { "de.starting", "Wird gestartet..." },
        { "de.signature", "Signatur wird geprüft..." },
        { "de.package", "Paket wird geprüft..." },
        { "de.unpack", "Update wird entpackt..." },
        { "de.launch", "HighNet wird gestartet..." },
        { "de.alreadyRunning", "HighNet läuft bereits." },
        { "de.errorTitle", "Fehler beim Start von HighNet" },
        { "de.errorBody", "HighNet konnte nicht gestartet werden.\r\n\r\n" },

        { "es.starting", "Iniciando..." },
        { "es.signature", "Verificando la firma..." },
        { "es.package", "Verificando el paquete..." },
        { "es.unpack", "Desempaquetando la actualización..." },
        { "es.launch", "Iniciando HighNet..." },
        { "es.alreadyRunning", "HighNet ya se está ejecutando." },
        { "es.errorTitle", "Error al iniciar HighNet" },
        { "es.errorBody", "No se pudo iniciar HighNet.\r\n\r\n" },

        { "fr.starting", "Démarrage..." },
        { "fr.signature", "Vérification de la signature..." },
        { "fr.package", "Vérification du paquet..." },
        { "fr.unpack", "Décompression de la mise à jour..." },
        { "fr.launch", "Démarrage de HighNet..." },
        { "fr.alreadyRunning", "HighNet est déjà en cours d'exécution." },
        { "fr.errorTitle", "Erreur de démarrage de HighNet" },
        { "fr.errorBody", "Impossible de démarrer HighNet.\r\n\r\n" },

        { "zh.starting", "正在启动..." },
        { "zh.signature", "正在验证签名..." },
        { "zh.package", "正在验证安装包..." },
        { "zh.unpack", "正在解压更新..." },
        { "zh.launch", "正在启动 HighNet..." },
        { "zh.alreadyRunning", "HighNet 已在运行。" },
        { "zh.errorTitle", "HighNet 启动错误" },
        { "zh.errorBody", "无法启动 HighNet。\r\n\r\n" },
    };

    [STAThread]
    private static int Main(string[] args)
    {
        uiLanguage = DetectUiLanguage();
        bool created;
        using (Mutex mutex = new Mutex(true, MutexName, out created))
        {
            if (!created)
            {
                MessageBox.Show(
                    T("alreadyRunning"),
                    "HighNet",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information);
                return 0;
            }

            bool verifyOnly = args.Length == 1 && args[0] == "--verify-package";
            SplashForm splash = null;
            string tuiReadyFile = null;
            try
            {
                string executable = Process.GetCurrentProcess().MainModule.FileName;
                long payloadLength;
                string buildId;
                byte[] payloadSha256;
                TuiBootstrapSplash tuiSplash = IsTuiBuild && !verifyOnly
                    ? new TuiBootstrapSplash(uiLanguage)
                    : null;
                if (tuiSplash != null)
                    tuiSplash.Show(T("package"), 0);
                ReadFooter(executable, out payloadLength, out buildId, out payloadSha256);

                if (!verifyOnly && !IsTuiBuild)
                {
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    splash = new SplashForm();
                    splash.Show();
                    Application.DoEvents();
                    Report(splash, T("signature"), 0);
                }

                if (!String.IsNullOrEmpty(ExpectedSignerThumbprint))
                    VerifyAuthenticodeSignature(executable);

                if (!verifyOnly && !IsTuiBuild)
                    Report(splash, T("package"), 0);
                VerifyPayloadHash(
                    executable,
                    payloadLength,
                    payloadSha256,
                    verifyOnly ? null : IsTuiBuild
                        ? new Action<int>(p => tuiSplash.Update(T("package"), p))
                        : new Action<int>(p => Report(splash, T("package"), p)));

                if (verifyOnly)
                    return 0;

                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string runtimeRoot = Environment.GetEnvironmentVariable("HIGHNET_RUNTIME_ROOT");
                string installBase = String.IsNullOrWhiteSpace(runtimeRoot)
                    ? Path.Combine(local, "HighNet")
                    : Path.GetFullPath(runtimeRoot);
                string installDir = Path.Combine(installBase, RuntimeDirectoryName);
                bool resumeTuiSession = false;
                string activeTuiRuntime = null;

                if (IsTuiBuild)
                {
                    bool activeIsTui;
                    string activeRuntime = FindActiveHighNetRuntime(out activeIsTui, out activeTuiRuntime);
                    if (!String.IsNullOrEmpty(activeRuntime))
                    {
                        if (activeIsTui)
                        {
                            installDir = SelectTuiSessionRuntime(installBase, buildId);
                            resumeTuiSession = true;
                            Console.WriteLine("Reconnecting to the TUI-owned VM session in a side-by-side runtime.");
                        }
                        else
                        {
                            string conflict =
                                "HighNet VM/session is already active (" + activeRuntime + "). " +
                                "TUI will not attach to or replace a runtime used by another session. " +
                                "Stop the VM from the UI/session that started it, then retry.";
                            int conflictUiExit;
                            if (TryRunConflictTui(executable, payloadLength, conflict, out conflictUiExit))
                                return conflictUiExit;
                            Console.Error.WriteLine(conflict);
                            return 2;
                        }
                    }
                }
                string stampPath = Path.Combine(installDir, ".highnet-build-id");

                if (!File.Exists(stampPath) ||
                    !String.Equals(File.ReadAllText(stampPath).Trim(), buildId, StringComparison.Ordinal))
                {
                    if (resumeTuiSession)
                    {
                        BuildTuiSessionRuntime(activeTuiRuntime, executable, payloadLength, installDir, buildId);
                    }
                    else
                    {
                        Directory.CreateDirectory(installDir);
                        if (!IsTuiBuild) Report(splash, T("unpack"), 0);
                        else tuiSplash.Update(T("unpack"), 0);
                        ExtractPayload(
                            executable,
                            payloadLength,
                            installDir,
                            IsTuiBuild
                                ? new Action<int>(p => tuiSplash.Update(T("unpack"), p))
                                : new Action<int>(p => Report(splash, T("unpack"), p)));
                        File.WriteAllText(stampPath, buildId, Encoding.ASCII);
                    }
                }

                string appPath = Path.Combine(installDir, AppExeName);
                if (!File.Exists(appPath))
                    throw new FileNotFoundException("HighNet runtime is incomplete", appPath);

                if (splash != null)
                {
                    Report(splash, T("launch"), 100);
                    splash.Hide();
                    splash.Dispose();
                    splash = null;
                }

                ProcessStartInfo start = new ProcessStartInfo();
                start.FileName = appPath;
                start.WorkingDirectory = installDir;
                start.UseShellExecute = false;
                if (IsTuiBuild)
                {
                    tuiReadyFile = Path.Combine(
                        Path.GetTempPath(),
                        "highnet-tui-ready-" + Guid.NewGuid().ToString("N") + ".signal");
                    start.EnvironmentVariables["HIGHNET_TUI_READY_FILE"] = tuiReadyFile;
                    if (tuiSplash != null)
                        tuiSplash.Update(T("launch"), 0);
                }
                List<string> launchArguments = new List<string>();
                if (!String.IsNullOrEmpty(DefaultLaunchArgument))
                    launchArguments.Add(DefaultLaunchArgument);
                launchArguments.AddRange(args);
                start.Arguments = JoinArguments(launchArguments.ToArray());
                Process app = Process.Start(start);
                if (IsTuiBuild && tuiSplash != null)
                {
                    if (WaitForTuiReady(app, tuiReadyFile, 20000))
                        tuiSplash.Complete(T("launch"));
                    else
                    {
                        string startupFailure = app.HasExited
                            ? "TUI exited before its renderer became ready (exit " + app.ExitCode + ")."
                            : "TUI renderer did not become ready within 20 seconds.";
                        tuiSplash.Fail(startupFailure);
                        Console.Error.WriteLine("[!] " + startupFailure);
                    }
                }
                app.WaitForExit();
                if (IsTuiBuild && app.ExitCode != 0)
                    Console.Error.WriteLine("[!] HighNet TUI exited with code " + app.ExitCode + ".");
                return app.ExitCode;
            }
            catch (Exception ex)
            {
                if (verifyOnly)
                    return 1;
                if (IsTuiBuild)
                {
                    Console.Error.WriteLine("HighNet TUI could not start: " + ex.Message);
                    return 1;
                }
                if (splash != null)
                {
                    splash.Hide();
                    splash.Dispose();
                    splash = null;
                }
                MessageBox.Show(
                    T("errorBody") + ex.Message,
                    T("errorTitle"),
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error);
                return 1;
            }
            finally
            {
                if (!String.IsNullOrEmpty(tuiReadyFile))
                {
                    try { if (File.Exists(tuiReadyFile)) File.Delete(tuiReadyFile); } catch { }
                }
                if (splash != null)
                    splash.Dispose();
                try { mutex.ReleaseMutex(); } catch { }
            }
        }
    }

    private static void Report(SplashForm splash, string status, int percent)
    {
        if (splash == null)
            return;
        splash.SetStatus(status, percent);
        Application.DoEvents();
    }

    private static string T(string key)
    {
        string value;
        if (UiText.TryGetValue(uiLanguage + "." + key, out value))
            return value;
        if (UiText.TryGetValue("en." + key, out value))
            return value;
        return key;
    }

    private static string FindActiveHighNetRuntime(out bool isTuiRuntime, out string runtimeDirectory)
    {
        isTuiRuntime = false;
        runtimeDirectory = null;
        string[] processNames = { "start_vm", "qemu-system-x86_64" };
        foreach (string processName in processNames)
        {
            foreach (Process process in Process.GetProcessesByName(processName))
            {
                using (process)
                {
                    try
                    {
                        string image = process.MainModule == null ? "" : process.MainModule.FileName;
                        bool tuiRuntime = image.IndexOf("\\runtime-tui", StringComparison.OrdinalIgnoreCase) >= 0;
                        bool guiRuntime = image.IndexOf("\\HighNet\\runtime\\", StringComparison.OrdinalIgnoreCase) >= 0;
                        bool highNetHost = String.Equals(processName, "start_vm", StringComparison.OrdinalIgnoreCase) &&
                            String.Equals(Path.GetFileName(image), "start_vm.exe", StringComparison.OrdinalIgnoreCase);
                        if (!tuiRuntime && !guiRuntime && !highNetHost) continue;

                        isTuiRuntime = tuiRuntime;
                        if (tuiRuntime)
                        {
                            string directory = Path.GetDirectoryName(image);
                            if (String.Equals(processName, "qemu-system-x86_64", StringComparison.OrdinalIgnoreCase))
                            {
                                DirectoryInfo parent = Directory.GetParent(directory);
                                if (parent != null) parent = parent.Parent;
                                if (parent != null) directory = parent.FullName;
                            }
                            runtimeDirectory = directory;
                        }
                        return (tuiRuntime ? "TUI " : "OTHER ") + processName + " PID " + process.Id;
                    }
                    catch
                    {
                        // Ignore unrelated or protected processes we cannot inspect.
                    }
                }
            }
        }
        return null;
    }

    private static string SelectTuiSessionRuntime(string installBase, string buildId)
    {
        string basePath = Path.Combine(installBase, RuntimeDirectoryName + "-session-" + buildId);
        string stampPath = Path.Combine(basePath, ".highnet-build-id");
        try
        {
            if (File.Exists(stampPath) &&
                String.Equals(File.ReadAllText(stampPath).Trim(), buildId, StringComparison.Ordinal) &&
                File.Exists(Path.Combine(basePath, AppExeName)) &&
                File.Exists(Path.Combine(basePath, "_internal", "tui", "highnet-tui-runtime.exe")))
                return basePath;
        }
        catch { }
        if (!Directory.Exists(basePath)) return basePath;
        return basePath + "-" + Guid.NewGuid().ToString("N");
    }

    private static void BuildTuiSessionRuntime(
        string sourceRuntime,
        string executable,
        long payloadLength,
        string destination,
        string buildId)
    {
        string sourceInternal = Path.Combine(sourceRuntime, "_internal");
        string targetInternal = Path.Combine(destination, "_internal");
        if (!Directory.Exists(sourceInternal))
            throw new DirectoryNotFoundException("The active TUI runtime has no _internal directory: " + sourceInternal);

        Directory.CreateDirectory(targetInternal);
        string sourcePrefix = sourceInternal.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (string sourceDirectory in Directory.GetDirectories(sourceInternal, "*", SearchOption.AllDirectories))
        {
            string relative = sourceDirectory.Substring(sourcePrefix.Length);
            Directory.CreateDirectory(Path.Combine(targetInternal, relative));
        }
        Directory.CreateDirectory(Path.Combine(targetInternal, "tui"));

        foreach (string sourceFile in Directory.GetFiles(sourceInternal, "*", SearchOption.AllDirectories))
        {
            string relative = sourceFile.Substring(sourcePrefix.Length);
            if (String.Equals(relative, Path.Combine("tui", "highnet-tui-runtime.exe"), StringComparison.OrdinalIgnoreCase) ||
                String.Equals(relative, Path.Combine("tui", "THIRD_PARTY_NOTICES.md"), StringComparison.OrdinalIgnoreCase))
                continue;

            string targetFile = Path.GetFullPath(Path.Combine(targetInternal, relative));
            string safeRoot = targetInternal.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            if (!targetFile.StartsWith(safeRoot, StringComparison.OrdinalIgnoreCase))
                throw new IOException("Active runtime contains an unsafe relative path: " + relative);
            string parent = Path.GetDirectoryName(targetFile);
            if (!Directory.Exists(parent)) Directory.CreateDirectory(parent);
            if (!CreateHardLink(targetFile, sourceFile, IntPtr.Zero))
            {
                int error = Marshal.GetLastWin32Error();
                throw new IOException(
                    "Could not share active TUI runtime file " + sourceFile + " (Win32 " + error + ").",
                    new Win32Exception(error));
            }
        }

        Directory.CreateDirectory(destination);
        ExtractPayloadEntry(executable, payloadLength, "start_vm.exe", Path.Combine(destination, AppExeName));
        ExtractPayloadEntry(executable, payloadLength, "_internal/tui/highnet-tui-runtime.exe",
            Path.Combine(targetInternal, "tui", "highnet-tui-runtime.exe"));
        ExtractPayloadEntry(executable, payloadLength, "_internal/tui/THIRD_PARTY_NOTICES.md",
            Path.Combine(targetInternal, "tui", "THIRD_PARTY_NOTICES.md"));
        File.WriteAllText(Path.Combine(destination, ".highnet-build-id"), buildId, Encoding.ASCII);
    }

    private static void ExtractPayloadEntry(string executable, long payloadLength, string entryName, string destination)
    {
        using (FileStream file = new FileStream(executable, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (BoundedStream payload = new BoundedStream(
            file, file.Length - FooterSize - payloadLength, payloadLength))
        using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read, true))
        {
            ZipArchiveEntry entry = archive.GetEntry(entryName);
            if (entry == null) throw new FileNotFoundException("TUI session payload entry is missing", entryName);
            string parent = Path.GetDirectoryName(destination);
            if (!Directory.Exists(parent)) Directory.CreateDirectory(parent);
            using (Stream input = entry.Open())
            using (FileStream output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                input.CopyTo(output);
        }
    }

    private static bool TryRunConflictTui(string executable, long payloadLength, string message, out int exitCode)
    {
        exitCode = 2;
        string tempRoot = Path.Combine(Path.GetTempPath(), "HighNet", "TUI-conflict-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tempRoot);
            string tuiPath = ExtractConflictTuiRuntime(executable, payloadLength, tempRoot);
            if (String.IsNullOrEmpty(tuiPath)) return false;
            ProcessStartInfo start = new ProcessStartInfo();
            start.FileName = tuiPath;
            start.WorkingDirectory = tempRoot;
            start.UseShellExecute = false;
            start.EnvironmentVariables["HIGHNET_TUI_STARTUP_ERROR"] = message;
            using (Process ui = Process.Start(start))
            {
                if (ui == null) return false;
                ui.WaitForExit();
                exitCode = ui.ExitCode;
                return true;
            }
        }
        catch
        {
            return false;
        }
        finally
        {
            try { if (Directory.Exists(tempRoot)) Directory.Delete(tempRoot, true); } catch { }
        }
    }

    private static string ExtractConflictTuiRuntime(string executable, long payloadLength, string destination)
    {
        const string entryName = "_internal/tui/highnet-tui-runtime.exe";
        using (FileStream file = new FileStream(executable, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (BoundedStream payload = new BoundedStream(
            file, file.Length - FooterSize - payloadLength, payloadLength))
        using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read, true))
        {
            ZipArchiveEntry entry = archive.GetEntry(entryName);
            if (entry == null) return null;
            string target = Path.Combine(destination, "highnet-tui-runtime.exe");
            using (Stream input = entry.Open())
            using (FileStream output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                input.CopyTo(output);
            return target;
        }
    }

    /// <summary>
    /// Language for the splash: the choice saved by the app, then the Windows
    /// preferred UI language list, then English (same rule as the web UI).
    /// </summary>
    private static string DetectUiLanguage()
    {
        string saved = null;
        string[] preferred = null;
        try { saved = ReadSavedLanguage(); } catch (Exception) { }
        try { preferred = ReadPreferredUiLanguages(); } catch (Exception) { }
        return ResolveUiLanguage(saved, preferred);
    }

    private static string ResolveUiLanguage(string saved, string[] preferred)
    {
        if (!String.IsNullOrEmpty(saved) &&
            !String.Equals(saved, "auto", StringComparison.OrdinalIgnoreCase))
        {
            string savedCode = NormalizeLanguage(saved);
            if (savedCode != null)
                return savedCode;
        }
        if (preferred != null)
        {
            foreach (string item in preferred)
            {
                string code = NormalizeLanguage(item);
                if (code != null)
                    return code;
            }
        }
        return "en";
    }

    private static string NormalizeLanguage(string value)
    {
        if (String.IsNullOrEmpty(value))
            return null;
        string code = value.Trim().ToLowerInvariant();
        int separator = code.IndexOfAny(new char[] { '-', '_' });
        if (separator >= 0)
            code = code.Substring(0, separator);
        foreach (string supported in UiLanguages)
        {
            if (supported == code)
                return supported;
        }
        return null;
    }

    private static string[] ReadPreferredUiLanguages()
    {
        try
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(
                @"Control Panel\International\User Profile"))
            {
                if (key != null)
                {
                    string[] languages = key.GetValue("Languages") as string[];
                    if (languages != null && languages.Length > 0)
                        return languages;
                }
            }
        }
        catch (Exception) { }

        try
        {
            CultureInfo culture = CultureInfo.CurrentUICulture;
            if (culture != null && !String.IsNullOrEmpty(culture.Name))
                return new string[] { culture.Name };
        }
        catch (Exception) { }
        return new string[0];
    }

    private static string ReadSavedLanguage()
    {
        string path = Path.Combine(DataDirectory(), ".highnet_ui_preferences.json");
        return ReadJsonString(path, "language");
    }

    private static string DataDirectory()
    {
        string configured = Environment.GetEnvironmentVariable("HIGHNET_DATA_DIR");
        if (String.IsNullOrEmpty(configured))
        {
            string clientConfig = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                "HighNet",
                "client.json");
            configured = ReadJsonString(clientConfig, "data_dir");
        }
        if (!String.IsNullOrEmpty(configured))
        {
            configured = Environment.ExpandEnvironmentVariables(configured.Trim());
            if (configured.Length > 0)
                return configured;
        }
        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "HighNet",
            "data");
    }

    /// <summary>
    /// Minimal reader for a string property of the small JSON files written by
    /// the app; keeps the bootstrapper free of extra JSON dependencies.
    /// </summary>
    private static string ReadJsonString(string path, string property)
    {
        try
        {
            if (String.IsNullOrEmpty(path) || !File.Exists(path))
                return null;
            string text = File.ReadAllText(path, Encoding.UTF8);
            string needle = "\"" + property + "\"";
            int index = text.IndexOf(needle, StringComparison.Ordinal);
            if (index < 0)
                return null;
            int colon = text.IndexOf(':', index + needle.Length);
            if (colon < 0)
                return null;
            int quote = text.IndexOf('"', colon + 1);
            if (quote < 0)
                return null;

            StringBuilder value = new StringBuilder();
            for (int i = quote + 1; i < text.Length; i++)
            {
                char current = text[i];
                if (current == '\\' && i + 1 < text.Length)
                {
                    char escaped = text[++i];
                    switch (escaped)
                    {
                        case '"': value.Append('"'); break;
                        case '\\': value.Append('\\'); break;
                        case '/': value.Append('/'); break;
                        case 'b': value.Append('\b'); break;
                        case 'f': value.Append('\f'); break;
                        case 'n': value.Append('\n'); break;
                        case 'r': value.Append('\r'); break;
                        case 't': value.Append('\t'); break;
                        case 'u':
                            if (i + 4 < text.Length)
                            {
                                value.Append((char)Convert.ToInt32(text.Substring(i + 1, 4), 16));
                                i += 4;
                            }
                            break;
                        default:
                            value.Append(escaped);
                            break;
                    }
                    continue;
                }
                if (current == '"')
                    break;
                value.Append(current);
            }
            return value.ToString();
        }
        catch (Exception)
        {
            return null;
        }
    }

    private static string JoinArguments(string[] args)
    {
        StringBuilder result = new StringBuilder();
        for (int i = 0; i < args.Length; i++)
        {
            if (i > 0) result.Append(' ');
            result.Append(QuoteArgument(args[i] ?? ""));
        }
        return result.ToString();
    }

    private static string QuoteArgument(string value)
    {
        StringBuilder quoted = new StringBuilder();
        quoted.Append('"');
        int slashes = 0;
        foreach (char character in value)
        {
            if (character == '\\')
            {
                slashes++;
                continue;
            }
            if (character == '"')
            {
                quoted.Append('\\', slashes * 2 + 1).Append('"');
                slashes = 0;
                continue;
            }
            quoted.Append('\\', slashes).Append(character);
            slashes = 0;
        }
        quoted.Append('\\', slashes * 2).Append('"');
        return quoted.ToString();
    }

    private static void ReadFooter(
        string executable,
        out long payloadLength,
        out string buildId,
        out byte[] payloadSha256)
    {
        using (FileStream stream = new FileStream(executable, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            if (stream.Length < FooterSize) throw new InvalidDataException("Build payload footer is missing");
            stream.Position = stream.Length - FooterSize;
            byte[] footer = new byte[FooterSize];
            ReadExactly(stream, footer, 0, footer.Length);
            payloadLength = BitConverter.ToInt64(footer, 0);
            buildId = Encoding.ASCII.GetString(footer, 8, 32).TrimEnd('\0');
            payloadSha256 = new byte[32];
            Buffer.BlockCopy(footer, 40, payloadSha256, 0, payloadSha256.Length);
            string magic = Encoding.ASCII.GetString(footer, 72, 8);
            if (magic != FooterMagic || payloadLength <= 0 ||
                payloadLength > stream.Length - FooterSize)
                throw new InvalidDataException("Build payload footer is invalid");
        }
    }

    private static void VerifyPayloadHash(
        string executable,
        long payloadLength,
        byte[] expectedHash,
        Action<int> progress)
    {
        byte[] actualHash;
        using (FileStream file = new FileStream(
            executable, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (BoundedStream payload = new BoundedStream(
            file, file.Length - FooterSize - payloadLength, payloadLength))
        using (SHA256 sha256 = SHA256.Create())
        {
            byte[] buffer = new byte[1024 * 1024];
            long processed = 0;
            int lastPercent = -1;
            int read;
            while ((read = payload.Read(buffer, 0, buffer.Length)) > 0)
            {
                sha256.TransformBlock(buffer, 0, read, null, 0);
                processed += read;
                if (progress != null && payloadLength > 0)
                {
                    int percent = (int)(processed * 100 / payloadLength);
                    if (percent != lastPercent)
                    {
                        lastPercent = percent;
                        progress(percent);
                    }
                }
            }
            sha256.TransformFinalBlock(new byte[0], 0, 0);
            actualHash = sha256.Hash;
        }

        int difference = 0;
        for (int i = 0; i < expectedHash.Length; i++)
            difference |= expectedHash[i] ^ actualHash[i];
        if (difference != 0)
            throw new InvalidDataException("Application payload integrity check failed");
    }

    private static void VerifyAuthenticodeSignature(string executable)
    {
        using (X509Certificate certificate = X509Certificate.CreateFromSignedFile(executable))
        using (X509Certificate2 signer = new X509Certificate2(certificate))
        {
            string expected = ExpectedSignerThumbprint.Replace(" ", "").ToUpperInvariant();
            if (!String.Equals(signer.Thumbprint, expected, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Application signer does not match the trusted publisher");
        }

        IntPtr path = IntPtr.Zero;
        IntPtr fileInfoPointer = IntPtr.Zero;
        try
        {
            path = Marshal.StringToCoTaskMemUni(executable);
            WINTRUST_FILE_INFO fileInfo = new WINTRUST_FILE_INFO();
            fileInfo.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_FILE_INFO));
            fileInfo.pcwszFilePath = path;
            fileInfoPointer = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(WINTRUST_FILE_INFO)));
            Marshal.StructureToPtr(fileInfo, fileInfoPointer, false);

            WINTRUST_DATA trustData = new WINTRUST_DATA();
            trustData.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_DATA));
            trustData.dwUIChoice = 2; // WTD_UI_NONE
            trustData.dwUnionChoice = 1; // WTD_CHOICE_FILE
            trustData.pFile = fileInfoPointer;
            trustData.dwStateAction = 1; // WTD_STATEACTION_VERIFY
            trustData.dwProvFlags = 0x00001000; // WTD_CACHE_ONLY_URL_RETRIEVAL

            uint result = WinVerifyTrust(IntPtr.Zero, GenericVerifyV2, ref trustData);
            trustData.dwStateAction = 2; // WTD_STATEACTION_CLOSE
            WinVerifyTrust(IntPtr.Zero, GenericVerifyV2, ref trustData);
            if (result != 0)
                throw new InvalidDataException("Application Authenticode signature is not trusted");
        }
        finally
        {
            if (fileInfoPointer != IntPtr.Zero) Marshal.FreeHGlobal(fileInfoPointer);
            if (path != IntPtr.Zero) Marshal.FreeCoTaskMem(path);
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WINTRUST_FILE_INFO
    {
        public uint cbStruct;
        public IntPtr pcwszFilePath;
        public IntPtr hFile;
        public IntPtr pgKnownSubject;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct WINTRUST_DATA
    {
        public uint cbStruct;
        public IntPtr pPolicyCallbackData;
        public IntPtr pSIPClientData;
        public uint dwUIChoice;
        public uint fdwRevocationChecks;
        public uint dwUnionChoice;
        public IntPtr pFile;
        public uint dwStateAction;
        public IntPtr hWVTStateData;
        public IntPtr pwszURLReference;
        public uint dwProvFlags;
        public uint dwUIContext;
        public IntPtr pSignatureSettings;
    }

    [DllImport("wintrust.dll", ExactSpelling = true, PreserveSig = true)]
    private static extern uint WinVerifyTrust(
        IntPtr hwnd,
        [MarshalAs(UnmanagedType.LPStruct)] Guid actionId,
        ref WINTRUST_DATA trustData);

    private static void ExtractPayload(
        string executable,
        long payloadLength,
        string destination,
        Action<int> progress)
    {
        string fullRoot = Path.GetFullPath(destination).TrimEnd(Path.DirectorySeparatorChar) +
            Path.DirectorySeparatorChar;
        using (FileStream file = new FileStream(executable, FileMode.Open, FileAccess.Read, FileShare.Read))
        using (BoundedStream payload = new BoundedStream(
            file, file.Length - FooterSize - payloadLength, payloadLength))
        using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read, true))
        {
            long totalBytes = 0;
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                if (!entry.FullName.EndsWith("/", StringComparison.Ordinal))
                    totalBytes += entry.Length;
            }
            if (totalBytes <= 0)
                totalBytes = 1;

            long doneBytes = 0;
            int lastPercent = -1;
            byte[] buffer = new byte[1024 * 1024];
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                string relative = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                string target = Path.GetFullPath(Path.Combine(destination, relative));
                if (!target.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Unsafe path in application payload");
                if (entry.FullName.EndsWith("/", StringComparison.Ordinal))
                {
                    Directory.CreateDirectory(target);
                    continue;
                }
                string parent = Path.GetDirectoryName(target);
                if (!Directory.Exists(parent)) Directory.CreateDirectory(parent);
                using (Stream input = entry.Open())
                using (FileStream output = new FileStream(target, FileMode.Create, FileAccess.Write, FileShare.None))
                {
                    int read;
                    while ((read = input.Read(buffer, 0, buffer.Length)) > 0)
                    {
                        output.Write(buffer, 0, read);
                        doneBytes += read;
                        if (progress != null)
                        {
                            int percent = (int)(doneBytes * 100 / totalBytes);
                            if (percent != lastPercent)
                            {
                                lastPercent = percent;
                                progress(percent);
                            }
                        }
                    }
                }
            }
        }
    }

    private static void ReadExactly(Stream stream, byte[] buffer, int offset, int count)
    {
        while (count > 0)
        {
            int read = stream.Read(buffer, offset, count);
            if (read <= 0) throw new EndOfStreamException();
            offset += read;
            count -= read;
        }
    }

    private static bool WaitForTuiReady(Process app, string readyFile, int timeoutMilliseconds)
    {
        int elapsed = 0;
        const int interval = 50;
        while (elapsed < timeoutMilliseconds)
        {
            if (File.Exists(readyFile)) return true;
            if (app.HasExited) return false;
            Thread.Sleep(interval);
            elapsed += interval;
        }
        return File.Exists(readyFile);
    }

    private sealed class TuiBootstrapSplash
    {
        private readonly string language;
        private bool visible;
        private int statusTop;
        private int frame;
        private bool complete;
        private bool virtualTerminal;

        public TuiBootstrapSplash(string languageCode)
        {
            language = languageCode;
        }

        public void Show(string stage, int value)
        {
            try
            {
                Console.OutputEncoding = new UTF8Encoding(false);
                Console.Title = "HighNet TUI";
                virtualTerminal = EnableVirtualTerminalOutput();
                for (int i = 0; i < 7; i++) Console.WriteLine();
                Console.WriteLine("***");
                Console.WriteLine("***   *                       *                             **          *        *");
                Console.WriteLine("***   ****                   ***      **** ***             ****        ****     ****             ***");
                Console.WriteLine("***   *******                ***      **** ***             ****        ******   ****             ***");
                Console.WriteLine("***   ***********            ************* ***  ********** **********  *******  ****  ******** *******");
                Console.WriteLine("*********  *********         ************* *** ****   **** ****   **** *** **** **** ***    ***  ***");
                Console.WriteLine("*********  **** ****         ***      **** *** ***     *** ****    *** ***   ******* *********** ***");
                Console.WriteLine("***  ****  ****              ***      **** *** ****   **** ****    *** ***    ****** ***     *   ***");
                Console.WriteLine("***   ***  ***               ***      **** ***  ********** ****    *** ***     *****  *********  *****");
                Console.WriteLine("***   ***                                              ***                               **");
                Console.WriteLine("***   *                                          *********");
                Console.WriteLine("***                                              *******");
                for (int i = 0; i < 7; i++) Console.WriteLine();
                Console.WriteLine(language == "ru"
                    ? "  ДЕЦЕНТРАЛИЗОВАННЫЕ ВЫЧИСЛЕНИЯ  /  ТЕРМИНАЛЬНАЯ НОДА"
                    : "  DECENTRALIZED COMPUTE  /  TERMINAL NODE CONSOLE");
                Console.WriteLine();
                statusTop = Console.CursorTop;
                Console.WriteLine();
                Console.WriteLine();
                visible = true;
                Update(stage, value);
            }
            catch (IOException) { visible = false; }
            catch (InvalidOperationException) { visible = false; }
            catch (ArgumentOutOfRangeException) { visible = false; }
        }

        public void Update(string stage, int value)
        {
            if (!visible) return;
            try
            {
                int safe = Math.Max(0, Math.Min(100, value));
                complete = stage == T("launch") && safe >= 100;
                string spinner = new[] { "◐", "◓", "◑", "◒" }[frame++ % 4];
                int width = 78;
                try { width = Math.Max(40, Console.WindowWidth - 1); }
                catch (IOException) { }
                catch (InvalidOperationException) { }

                if (virtualTerminal)
                    Console.Write("\u001b[2A\r");
                else
                    Console.SetCursorPosition(0, statusTop);
                string status = (complete ? "  ✓  " : "  " + spinner + "  ") + stage;
                int filled = safe * 32 / 100;
                string bar = "  [" + new string('━', filled) + new string('─', 32 - filled) + "]  " + safe + "%";
                if (status.Length > width) status = status.Substring(0, width);
                if (bar.Length > width) bar = bar.Substring(0, width);
                if (virtualTerminal) Console.Write("\u001b[2K");
                Console.Write(virtualTerminal ? status : status.PadRight(width));
                Console.Write("\r\n");
                if (virtualTerminal) Console.Write("\u001b[2K");
                Console.Write(virtualTerminal ? bar : bar.PadRight(width));
                Console.Write("\r\n");
            }
            catch (IOException) { visible = false; }
            catch (InvalidOperationException) { visible = false; }
            catch (ArgumentOutOfRangeException) { visible = false; }
        }

        private static bool EnableVirtualTerminalOutput()
        {
            const int StdOutputHandle = -11;
            const uint EnableVirtualTerminalProcessing = 0x0004;
            IntPtr handle = GetStdHandle(StdOutputHandle);
            uint mode;
            if (handle == IntPtr.Zero || handle == new IntPtr(-1) || !GetConsoleMode(handle, out mode))
                return false;
            return SetConsoleMode(handle, mode | EnableVirtualTerminalProcessing);
        }

        public void Complete(string stage)
        {
            Update(stage, 100);
            if (visible) Console.WriteLine();
        }

        public void Fail(string message)
        {
            try
            {
                if (virtualTerminal) Console.Write("\u001b[2A\r\u001b[2K");
                else Console.SetCursorPosition(0, statusTop);
                string text = "  !  " + message;
                int width = 78;
                try { width = Math.Max(40, Console.WindowWidth - 1); }
                catch (IOException) { }
                catch (InvalidOperationException) { }
                if (text.Length > width) text = text.Substring(0, width);
                Console.Write(virtualTerminal ? text : text.PadRight(width));
                Console.Write("\r\n");
                if (virtualTerminal) Console.Write("\u001b[2K");
                Console.Write(virtualTerminal ? "  Startup failed" : "  Startup failed".PadRight(width));
                Console.Write("\r\n");
            }
            catch (IOException) { visible = false; }
            catch (InvalidOperationException) { visible = false; }
            catch (ArgumentOutOfRangeException) { visible = false; }
        }
    }

    private sealed class SplashForm : Form
    {
        private readonly Font statusFont;
        private readonly Font logoFont;
        private readonly Font percentFont;
        private readonly Font taglineFont;
        private readonly Bitmap backgroundBitmap;
        private readonly Bitmap logoBitmap;
        private string statusText;
        private int percent;

        public SplashForm()
        {
            Text = "HighNet";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            ShowInTaskbar = false;
            TopMost = true;
            AutoScaleMode = AutoScaleMode.None;
            BackColor = Color.FromArgb(23, 21, 28);
            ClientSize = new Size(420, 240);
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint,
                true);

            statusFont = new Font("Segoe UI", 9.5F);
            logoFont = new Font("Segoe UI", 22F, FontStyle.Bold);
            percentFont = new Font("Segoe UI", 8F);
            taglineFont = new Font("Segoe UI", 8F);
            backgroundBitmap = LoadResourceBitmap("HighNetSplashBg");
            logoBitmap = LoadResourceBitmap("HighNetSplashIcon");
            statusText = T("starting");
        }

        public void SetStatus(string text, int value)
        {
            statusText = text;
            if (value < 0) value = 0;
            if (value > 100) value = 100;
            percent = value;
            Invalidate();
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            UpdateWindowRegion();
        }

        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if (IsHandleCreated)
                UpdateWindowRegion();
        }

        private void UpdateWindowRegion()
        {
            using (GraphicsPath path = RoundRect(
                new RectangleF(0f, 0f, ClientSize.Width, ClientSize.Height), 20f))
            {
                Region previous = Region;
                Region = new Region(path);
                if (previous != null)
                    previous.Dispose();
            }
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            RectangleF bounds = new RectangleF(0f, 0f, ClientSize.Width, ClientSize.Height);

            if (backgroundBitmap != null)
            {
                DrawCover(g, backgroundBitmap, bounds);
                using (LinearGradientBrush veil = new LinearGradientBrush(
                    new RectangleF(0f, 0f, bounds.Width, 124f),
                    Color.FromArgb(104, 10, 7, 16),
                    Color.FromArgb(0, 10, 7, 16),
                    90f))
                {
                    g.FillRectangle(veil, 0f, 0f, bounds.Width, 124f);
                }
            }
            else
            {
                using (LinearGradientBrush background = new LinearGradientBrush(
                    bounds, Color.FromArgb(37, 27, 54), Color.FromArgb(18, 16, 23), 50f))
                {
                    g.FillRectangle(background, bounds);
                }
            }

            RectangleF logo = new RectangleF(30f, 32f, 56f, 56f);
            if (logoBitmap != null)
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                g.PixelOffsetMode = PixelOffsetMode.HighQuality;
                g.DrawImage(logoBitmap, logo);
            }
            else
            {
                using (GraphicsPath logoPath = RoundRect(logo, 16f))
                using (LinearGradientBrush logoBrush = new LinearGradientBrush(
                    new RectangleF(logo.X, logo.Y, logo.Width, logo.Height + 1f),
                    Color.FromArgb(123, 75, 214), Color.FromArgb(198, 158, 255), 60f))
                {
                    g.FillPath(logoBrush, logoPath);
                }
                TextRenderer.DrawText(
                    g, "H", logoFont, Rectangle.Round(logo), Color.White,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                    TextFormatFlags.NoPadding);
            }

            TextRenderer.DrawText(
                g, statusText, statusFont,
                new Rectangle(33, 161, 276, 18), Color.FromArgb(18, 12, 24),
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter |
                TextFormatFlags.EndEllipsis | TextFormatFlags.NoPadding);
            TextRenderer.DrawText(
                g, statusText, statusFont,
                new Rectangle(32, 159, 276, 18), Color.FromArgb(232, 224, 244),
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter |
                TextFormatFlags.EndEllipsis | TextFormatFlags.NoPadding);

            TextRenderer.DrawText(
                g, percent + "%", percentFont,
                new Rectangle(316, 161, 72, 16), Color.FromArgb(18, 12, 24),
                TextFormatFlags.Right | TextFormatFlags.NoPadding);
            TextRenderer.DrawText(
                g, percent + "%", percentFont,
                new Rectangle(315, 160, 72, 16), Color.FromArgb(238, 231, 250),
                TextFormatFlags.Right | TextFormatFlags.NoPadding);

            RectangleF track = new RectangleF(32f, 188f, 356f, 8f);
            using (GraphicsPath trackPath = RoundRect(track, 4f))
            using (SolidBrush trackBrush = new SolidBrush(Color.FromArgb(70, 255, 255, 255)))
            {
                g.FillPath(trackBrush, trackPath);
            }

            if (percent > 0)
            {
                float width = track.Width * percent / 100f;
                if (width < track.Height) width = track.Height;
                RectangleF fill = new RectangleF(track.X, track.Y, width, track.Height);
                using (GraphicsPath fillPath = RoundRect(fill, 4f))
                using (LinearGradientBrush fillBrush = new LinearGradientBrush(
                    new RectangleF(track.X, track.Y, track.Width, track.Height),
                    Color.FromArgb(143, 92, 255), Color.FromArgb(226, 199, 255), 0f))
                {
                    g.FillPath(fillBrush, fillPath);
                }
            }

            TextRenderer.DrawText(
                g, "HighNet IV. Epoch of Nemesis", taglineFont,
                new Rectangle(32, 204, 356, 18), Color.FromArgb(222, 208, 238),
                TextFormatFlags.Left | TextFormatFlags.VerticalCenter |
                TextFormatFlags.NoPadding);
        }

        private static void DrawCover(Graphics g, Image image, RectangleF bounds)
        {
            float scale = Math.Max(bounds.Width / image.Width, bounds.Height / image.Height);
            float width = image.Width * scale;
            float height = image.Height * scale;
            float x = bounds.X + (bounds.Width - width) / 2f;
            float y = bounds.Y + (bounds.Height - height) / 2f;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.DrawImage(image, x, y, width, height);
        }

        private static Bitmap LoadResourceBitmap(string name)
        {
            try
            {
                using (Stream stream = Assembly.GetExecutingAssembly()
                    .GetManifestResourceStream(name))
                {
                    if (stream == null)
                        return null;
                    using (Image image = Image.FromStream(stream))
                        return new Bitmap(image);
                }
            }
            catch (Exception)
            {
                return null;
            }
        }

        private static GraphicsPath RoundRect(RectangleF rect, float radius)
        {
            float diameter = radius * 2f;
            GraphicsPath path = new GraphicsPath();
            path.AddArc(rect.X, rect.Y, diameter, diameter, 180f, 90f);
            path.AddArc(rect.Right - diameter, rect.Y, diameter, diameter, 270f, 90f);
            path.AddArc(rect.Right - diameter, rect.Bottom - diameter, diameter, diameter, 0f, 90f);
            path.AddArc(rect.X, rect.Bottom - diameter, diameter, diameter, 90f, 90f);
            path.CloseFigure();
            return path;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                statusFont.Dispose();
                logoFont.Dispose();
                percentFont.Dispose();
                taglineFont.Dispose();
                if (backgroundBitmap != null) backgroundBitmap.Dispose();
                if (logoBitmap != null) logoBitmap.Dispose();
            }
            base.Dispose(disposing);
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (e.CloseReason == CloseReason.UserClosing)
                e.Cancel = true;
            base.OnFormClosing(e);
        }
    }
}
