using System;
using System.Diagnostics;
using System.IO;

internal static class HighNetAutostartLauncher
{
    private static readonly object LogLock = new object();

    private static void WriteLog(string path, string line)
    {
        try
        {
            lock (LogLock)
                File.AppendAllText(path, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + line + Environment.NewLine);
        }
        catch { }
    }

    [STAThread]
    private static int Main()
    {
        string directory = AppDomain.CurrentDomain.BaseDirectory;
        string runtimeRoot = Directory.GetParent(directory).FullName;
        string executable = Path.Combine(directory, "start_vm.exe");
        DateTime newestRuntime = DateTime.MinValue;
        try
        {
            foreach (string candidate in Directory.GetDirectories(runtimeRoot, "runtime-tui-session-*"))
            {
                string candidateExe = Path.Combine(candidate, "start_vm.exe");
                if (!File.Exists(candidateExe)) continue;
                DateTime updated = Directory.GetLastWriteTimeUtc(candidate);
                if (updated > newestRuntime)
                {
                    newestRuntime = updated;
                    executable = candidateExe;
                }
            }
        }
        catch { }
        string logPath = Path.Combine(directory, "HighNetAutostart.log");
        if (!File.Exists(executable))
        {
            WriteLog(logPath, "ERROR start_vm.exe is missing.");
            return 1;
        }

        try
        {
            using (Process child = new Process())
            {
                child.StartInfo = new ProcessStartInfo
                {
                    FileName = executable,
                    Arguments = "--no-gui",
                    WorkingDirectory = directory,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                };
                child.OutputDataReceived += (sender, args) =>
                {
                    if (args.Data != null) WriteLog(logPath, args.Data);
                };
                child.ErrorDataReceived += (sender, args) =>
                {
                    if (args.Data != null) WriteLog(logPath, "ERROR " + args.Data);
                };
                if (!child.Start()) return 1;
                child.BeginOutputReadLine();
                child.BeginErrorReadLine();
                child.WaitForExit();
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error)
        {
            WriteLog(logPath, "ERROR " + error.Message);
            return 1;
        }
    }
}
