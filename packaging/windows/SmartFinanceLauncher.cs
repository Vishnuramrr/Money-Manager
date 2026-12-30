using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Threading;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Smart Finance AI")]
[assembly: System.Reflection.AssemblyDescription("Launcher for the existing local Smart Finance AI installation")]
[assembly: System.Reflection.AssemblyVersion("0.5.0.0")]

internal static class SmartFinanceLauncher {
    static readonly string HomeUrl = "http://127.0.0.1:5173/#dashboard";
    static Form progress;
    static Label status;
    static bool silent;

    [STAThread]
    static int Main(string[] args) {
        silent = args.Contains("--no-open") || args.Contains("--validate-only");
        bool ownsMutex;
        using (var mutex = new Mutex(true, "Local\\SmartFinanceAI.Startup", out ownsMutex)) {
            if (!ownsMutex) {
                if (!silent) MessageBox.Show("Smart Finance is already starting. Please wait a moment.", "Smart Finance AI");
                return 2;
            }
            try {
                string root = FindRoot();
                string python = Path.Combine(root, ".venv", "Scripts", "python.exe");
                string vite = Path.Combine(root, "frontend", "node_modules", "vite", "bin", "vite.js");
                string node = FindExecutable("node.exe", Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "nodejs", "node.exe"));
                string database = Environment.GetEnvironmentVariable("SMART_FINANCE_DATABASE");
                if (String.IsNullOrWhiteSpace(database)) database = Path.Combine(root, "database", "smart_finance.sqlite3");
                Require(python, "The existing Python environment is missing.");
                Require(vite, "The frontend dependencies are missing.");
                Require(database, "The existing ledger was not found. This launcher will never create or replace your ledger.");
                Require(Path.Combine(root, "frontend", "dist", "index.html"), "The frontend build is missing. Run scripts/build-windows-launcher.ps1.");
                if (args.Contains("--validate-only")) return 0;
                if (!silent) ShowProgress();
                SetStatus("Starting your local finance app...");
                EnsureServer("http://127.0.0.1:8000/api/profile", python,
                    "-B -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log", root, 60);
                EnsureServer("http://127.0.0.1:5173/", node,
                    Quote(vite) + " preview --host 127.0.0.1 --port 5173 --strictPort", Path.Combine(root, "frontend"), 30);
                string ollama = FindOptionalExecutable("ollama.exe", Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Ollama", "ollama.exe"));
                if (ollama != null && !Healthy("http://127.0.0.1:11434/api/version")) {
                    SetStatus("Starting the installed local AI service...");
                    Start(ollama, "serve", root, true);
                }
                if (!silent) Process.Start(new ProcessStartInfo(HomeUrl) { UseShellExecute = true });
                return 0;
            } catch (Exception error) {
                if (!silent) MessageBox.Show(error.Message, "Smart Finance AI", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            } finally {
                if (progress != null) progress.Dispose();
                mutex.ReleaseMutex();
            }
        }
    }

    static string FindRoot() {
        string configured = Environment.GetEnvironmentVariable("SMART_FINANCE_HOME");
        if (!String.IsNullOrWhiteSpace(configured)) {
            if (!IsRoot(configured)) throw new Exception("SMART_FINANCE_HOME does not point to the existing Smart Finance project.");
            return Path.GetFullPath(configured);
        }
        var dir = new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);
        for (int i = 0; dir != null && i < 5; i++, dir = dir.Parent) if (IsRoot(dir.FullName)) return dir.FullName;
        if (IsRoot(@"D:\Smart-Finance-AI")) return @"D:\Smart-Finance-AI";
        throw new Exception("The existing Smart Finance installation was not found. Keep this launcher in its dist folder, or set SMART_FINANCE_HOME to the project folder.");
    }
    static bool IsRoot(string root) { return File.Exists(Path.Combine(root, "api", "main.py")) && Directory.Exists(Path.Combine(root, "frontend")); }
    static void Require(string path, string message) { if (!File.Exists(path)) throw new Exception(message); }
    static string Quote(string value) { return "\"" + value + "\""; }
    static string FindExecutable(string name, string preferred) {
        string result = FindOptionalExecutable(name, preferred);
        if (result == null) throw new Exception(name + " is not installed. This launcher uses your existing Smart Finance installation.");
        return result;
    }
    static string FindOptionalExecutable(string name, string preferred) {
        if (File.Exists(preferred)) return preferred;
        foreach (string path in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator)) {
            try { string candidate = Path.Combine(path.Trim('"'), name); if (File.Exists(candidate)) return candidate; } catch (ArgumentException) {}
        }
        return null;
    }
    static bool Healthy(string url) {
        try {
            var request = (HttpWebRequest)WebRequest.Create(url);
            request.Timeout = 1500; request.ReadWriteTimeout = 1500; request.Proxy = null;
            using (var response = (HttpWebResponse)request.GetResponse()) return response.StatusCode == HttpStatusCode.OK;
        } catch (WebException) { return false; }
    }
    static Process Start(string file, string arguments, string cwd, bool offlineOllama) {
        var info = new ProcessStartInfo(file, arguments) { WorkingDirectory = cwd, UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden };
        if (offlineOllama) { info.EnvironmentVariables["OLLAMA_HOST"] = "127.0.0.1:11434"; info.EnvironmentVariables["OLLAMA_NO_CLOUD"] = "1"; }
        return Process.Start(info);
    }
    static void EnsureServer(string url, string file, string arguments, string cwd, int timeoutSeconds) {
        if (Healthy(url)) return;
        using (Process child = Start(file, arguments, cwd, false)) {
            var timer = Stopwatch.StartNew();
            while (timer.Elapsed.TotalSeconds < timeoutSeconds) {
                if (Healthy(url)) return;
                if (child.HasExited) throw new Exception("A local service could not start (exit " + child.ExitCode + "). Check that ports 8000 and 5173 are free and the existing app dependencies are installed.");
                Application.DoEvents(); Thread.Sleep(300);
            }
        }
        throw new Exception("A local service did not become ready. Check the existing app setup, then try the launcher again.");
    }
    static void SetStatus(string text) { if (status != null) { status.Text = text; progress.Refresh(); } }
    static void ShowProgress() {
        Application.EnableVisualStyles();
        progress = new Form { Text = "Smart Finance AI", Size = new Size(450, 170), StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false, ControlBox = false, BackColor = Color.FromArgb(247,244,253) };
        var title = new Label { Text = "Smart Finance AI", AutoSize = true, Location = new Point(25,22), ForeColor = Color.FromArgb(89,36,180), Font = new Font("Segoe UI",17,FontStyle.Bold) };
        status = new Label { Text = "Preparing your local workspace...", Location = new Point(27,70), Size = new Size(390,42), Font = new Font("Segoe UI",10) };
        progress.Controls.Add(title); progress.Controls.Add(status); progress.Show(); Application.DoEvents();
    }
}
