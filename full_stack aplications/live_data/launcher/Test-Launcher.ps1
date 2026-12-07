$ErrorActionPreference = 'Stop'
$compiler = @('Framework64', 'Framework') | ForEach-Object {
    Join-Path $env:WINDIR "Microsoft.NET/$_/v4.0.30319/csc.exe"
} | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (!$compiler) { throw 'Windows .NET Framework C# compiler was not found.' }
$fixture = Join-Path $env:TEMP ('mufo-launcher-test-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixture | Out-Null
@"
using System;
using System.IO;
class DockerFixture
{
    static int Main(string[] args)
    {
        if (Path.GetFileName(Environment.CurrentDirectory) != "V3 lab copy") return 8;
        string command = string.Join(" ", args);
        if (command == "compose up -d --build")
        {
            if (Environment.GetEnvironmentVariable("MUFO_FIXTURE_FAIL") == "1")
            {
                Console.Error.WriteLine("fixture build error");
                return 7;
            }
            return 0;
        }
        if (command != "compose port ui 8080") return 9;
        Console.WriteLine("127.0.0.1:" + Environment.GetEnvironmentVariable("MUFO_FIXTURE_PORT"));
        return 0;
    }
}
"@ | Set-Content -LiteralPath (Join-Path $fixture 'docker.cs') -Encoding UTF8
@"
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;
class LauncherFixture
{
    static int Main(string[] args)
    {
        string root = Path.Combine(args[0], "V3 lab copy");
        Directory.CreateDirectory(Path.Combine(root, "ui"));
        File.WriteAllText(Path.Combine(root, "compose.yaml"), "services: {}");
        File.WriteAllText(Path.Combine(root, "ui", "Dockerfile"), "");
        var flags = BindingFlags.NonPublic | BindingFlags.Static;
        var isProject = typeof(Launcher).GetMethod("IsProject", flags);
        if (!(bool)isProject.Invoke(null, new object[] {root}) ||
            (bool)isProject.Invoke(null, new object[] {args[0]})) return 2;
        var start = typeof(Launcher).GetMethod("Start", flags);
        var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        int port = ((IPEndPoint)listener.LocalEndpoint).Port;
        Environment.SetEnvironmentVariable("MUFO_FIXTURE_PORT", port.ToString());
        var server = new Thread(delegate() {
            using (var client = listener.AcceptTcpClient())
            using (var stream = client.GetStream())
            {
                var buffer = new byte[4096];
                stream.Read(buffer, 0, buffer.Length);
                var response = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nOK");
                stream.Write(response, 0, response.Length);
            }
        });
        server.IsBackground = true;
        server.Start();
        string url = (string)start.Invoke(null, new object[] {root});
        listener.Stop();
        if (url != "http://127.0.0.1:" + port + "/") return 3;
        Environment.SetEnvironmentVariable("MUFO_FIXTURE_FAIL", "1");
        try { start.Invoke(null, new object[] {root}); return 4; }
        catch (TargetInvocationException exc)
        {
            string message = exc.InnerException.Message;
            int lastLine = message.LastIndexOf('\n');
            if (lastLine < 0 || !message.Contains("Docker Compose failed")) return 5;
            string log = message.Substring(lastLine + 1);
            if (!File.ReadAllText(log).Contains("fixture build error")) return 6;
            File.Delete(log);
        }
        Console.WriteLine("Alternate project folder, requested Compose command, custom port, HTTP readiness, and build failure log verified.");
        return 0;
    }
}
"@ | Set-Content -LiteralPath (Join-Path $fixture 'test.cs') -Encoding UTF8
& $compiler /nologo ("/out:" + (Join-Path $fixture 'docker.exe')) (Join-Path $fixture 'docker.cs')
if ($LASTEXITCODE) { throw 'Docker fixture compilation failed.' }
$source = Join-Path $PSScriptRoot 'Launcher.cs'
& $compiler /nologo /main:LauncherFixture ("/out:" + (Join-Path $fixture 'test.exe')) /reference:System.Windows.Forms.dll /reference:System.Drawing.dll $source (Join-Path $fixture 'test.cs')
if ($LASTEXITCODE) { throw 'Launcher fixture compilation failed.' }
& (Join-Path $fixture 'test.exe') $fixture
if ($LASTEXITCODE) { throw "Launcher fixture failed with exit code $LASTEXITCODE." }
