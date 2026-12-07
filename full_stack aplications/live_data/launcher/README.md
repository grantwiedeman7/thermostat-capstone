# MUFO Collector Center desktop launcher

Download [MUFO-Collector-Center.exe](https://github.com/grantwiedeman7/thermostat-capstone/releases/download/mufo-launcher-v1.0.0/MUFO-Collector-Center.exe) and the [SHA-256 checksum](https://github.com/grantwiedeman7/thermostat-capstone/releases/download/mufo-launcher-v1.0.0/SHA256SUMS.txt). Compare the checksum with PowerShell's `Get-FileHash -Algorithm SHA256` before running the download.

## Use it on the lab laptop

Start Docker Desktop in Linux container mode and prepare a [configured project copy](../README.md). Put the single executable on the Windows desktop and double-click it. The launcher finds the usual V3 path under the current user's profile, or it opens a folder picker. Select the folder that contains `compose.yaml` and `ui/Dockerfile`. A folder with a different name or location works. The selection is requested again on later runs when the default path is absent.

The launcher shows **Building and starting Operator Center** and runs `docker compose up -d --build` in that folder. It finds the published port for the UI, waits for an HTTP success response, and displays the URL. **Copy Link** copies it. **OK** closes the popup while the containers keep running. Compose can resume a collector that was previously set to run, subject to the existing approval and environment gates.

If the build fails, the popup provides a log path. A Grafana build may fail because Docker cannot resolve or reach `registry.npmjs.org` for the ExcelJS dependency. Check the log for the registry and ask lab IT about network access. If the full project is already up and you only need UI code changes, run `docker compose up -d --build --no-deps ui` from the project root to avoid rebuilding Grafana.

## Source and build files

| File | Purpose |
| --- | --- |
| [Launcher.cs](Launcher.cs) | Windows Forms application with project selection, background Compose startup, local HTTP readiness check, link copying, and error logs. |
| [mufo.ico](mufo.ico) | Black-and-gold MUFO icon embedded into the executable. |
| [Build-Launcher.ps1](Build-Launcher.ps1) | Builds with the Windows .NET Framework compiler, checks the embedded icon and URL parsing, and writes a SHA-256 checksum for the output. |
| [Test-Launcher.ps1](Test-Launcher.ps1) | Uses a fake Docker executable and local HTTP fixture to test an alternate folder, configured port, readiness, and failed build handling. |
| [.gitignore](.gitignore) | Excludes generated local build output in `dist/`. |
| This README | Launcher download, use, troubleshooting, and build instructions. |

From this directory in Windows PowerShell:

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Build-Launcher.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Test-Launcher.ps1
~~~

The build produces `dist/MUFO Collector Center.exe` and `dist/SHA256SUMS.txt`. The compiler is Windows' .NET Framework compiler. Docker Desktop is required to run the launcher against V3. The fixture runs without invoking Docker.
