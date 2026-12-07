using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

static class Launcher
{
    static readonly string DefaultProject = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
        "thermostat-live_data_collector", "v3");

    sealed class CommandResult
    {
        public int Code;
        public string Output;
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--self-test")
        {
            using (var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath))
                return icon != null && ResolveUiUrl("127.0.0.1:8088\n") == "http://127.0.0.1:8088/" ? 0 : 1;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);

        string project = FindProject();
        if (project == null) return 0;
        using (var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath))
        using (var window = new Form())
        using (var label = new Label())
        using (var link = new TextBox())
        using (var copy = new Button())
        using (var ok = new Button())
        using (var worker = new BackgroundWorker())
        {
            window.Text = "MUFO Collector Center";
            window.Icon = icon;
            window.StartPosition = FormStartPosition.CenterScreen;
            window.ClientSize = new Size(490, 152);
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.MaximizeBox = false;
            window.MinimizeBox = false;
            label.SetBounds(16, 14, 458, 52);
            label.Text = "Building and starting Operator Center. This may take a few minutes.";
            link.SetBounds(16, 69, 458, 26);
            link.ReadOnly = true;
            link.Visible = false;
            copy.SetBounds(290, 106, 102, 30);
            copy.Text = "Copy Link";
            copy.Visible = false;
            copy.Click += delegate {
                Clipboard.SetText(link.Text);
                label.Text = "Collector Center is ready. Link copied.";
            };
            ok.SetBounds(400, 106, 74, 30);
            ok.Text = "OK";
            ok.Enabled = false;
            ok.Click += delegate { window.Close(); };
            window.Controls.AddRange(new Control[] { label, link, copy, ok });
            window.AcceptButton = ok;

            worker.DoWork += delegate(object sender, DoWorkEventArgs e) { e.Result = Start(project); };
            window.Shown += delegate { worker.RunWorkerAsync(); };
            worker.RunWorkerCompleted += delegate(object sender, RunWorkerCompletedEventArgs e)
            {
                ok.Enabled = true;
                if (e.Error != null)
                {
                    label.Text = "Collector Center could not be started.";
                    MessageBox.Show(window, e.Error.Message, "MUFO startup", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
                label.Text = "Collector Center is ready. Copy the link to open it in your browser.";
                link.Text = (string)e.Result;
                link.Visible = true;
                copy.Visible = true;
                link.SelectAll();
            };
            Application.Run(window);
        }
        return 0;
    }

    static string FindProject()
    {
        if (IsProject(DefaultProject)) return DefaultProject;
        string nearby = Path.GetDirectoryName(Application.ExecutablePath);
        if (IsProject(nearby)) return nearby;
        using (var picker = new FolderBrowserDialog())
        {
            picker.Description = "Choose the V3 folder that contains compose.yaml.";
            picker.ShowNewFolderButton = false;
            while (picker.ShowDialog() == DialogResult.OK)
            {
                if (IsProject(picker.SelectedPath)) return picker.SelectedPath;
                MessageBox.Show("Choose your V3 folder containing compose.yaml and ui.", "MUFO startup");
            }
        }
        return null;
    }

    static bool IsProject(string path)
    {
        return File.Exists(Path.Combine(path, "compose.yaml"))
            && File.Exists(Path.Combine(path, "ui", "Dockerfile"));
    }

    static CommandResult Docker(string project, string arguments)
    {
        var output = new StringBuilder();
        using (var process = new Process())
        {
            process.StartInfo = new ProcessStartInfo("docker.exe", arguments) {
                WorkingDirectory = project, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true
            };
            DataReceivedEventHandler collect = delegate(object sender, DataReceivedEventArgs e) {
                if (e.Data != null) lock (output) output.AppendLine(e.Data);
            };
            process.OutputDataReceived += collect;
            process.ErrorDataReceived += collect;
            try { process.Start(); }
            catch (Win32Exception) { throw new InvalidOperationException("Docker CLI could not start. Open Docker Desktop and check that Docker is installed."); }
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            process.WaitForExit();
            return new CommandResult { Code = process.ExitCode, Output = output.ToString() };
        }
    }

    static string Start(string project)
    {
        var compose = Docker(project, "compose up -d --build");
        if (compose.Code != 0)
        {
            string path = Path.Combine(Path.GetTempPath(), "mufo-compose-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".log");
            File.WriteAllText(path, compose.Output);
            throw new InvalidOperationException("Docker Compose failed. Make sure Docker Desktop is running. Build log:\n" + path);
        }

        var port = Docker(project, "compose port ui 8080");
        if (port.Code != 0)
            throw new InvalidOperationException("Compose started, but the UI port could not be found.");
        string url = ResolveUiUrl(port.Output);
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed < TimeSpan.FromSeconds(45))
        {
            try
            {
                var request = (HttpWebRequest)WebRequest.Create(url);
                request.Proxy = null;
                request.Timeout = 3000;
                request.AllowAutoRedirect = false;
                using (var response = (HttpWebResponse)request.GetResponse())
                    if (response.StatusCode == HttpStatusCode.OK) return url;
            }
            catch (WebException) { }
            Thread.Sleep(750);
        }
        throw new InvalidOperationException("Compose started, but the UI did not respond at " + url + ". Check Docker Desktop for UI container errors.");
    }

    static string ResolveUiUrl(string binding)
    {
        var match = Regex.Match(binding, @"(?m)^127\.0\.0\.1:(\d+)\s*$");
        if (!match.Success) throw new InvalidOperationException("The local V3 UI port could not be found.");
        return "http://127.0.0.1:" + match.Groups[1].Value + "/";
    }
}
