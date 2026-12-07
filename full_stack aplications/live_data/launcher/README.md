# MUFO Collector Center desktop launcher

Download [MUFO Collector Center.exe](MUFO%20Collector%20Center.exe) from this folder. On GitHub, open the file and choose **Download raw file**. The MUFO logo is built into the executable.

## Use it on the lab laptop

Start Docker Desktop in Linux container mode and prepare a [configured project copy](../README.md). Put the single executable on the Windows desktop and double-click it. The launcher finds the usual V3 path under the current user's profile, or it opens a folder picker. Select the folder that contains `compose.yaml` and `ui/Dockerfile`. A folder with a different name or location works. The selection is requested again on later runs when the default path is absent.

The launcher shows **Building and starting Operator Center** and runs `docker compose up -d --build` in that folder. It finds the published port for the UI, waits for an HTTP success response, and displays the URL. **Copy Link** copies it. **OK** closes the popup while the containers keep running. Compose can resume a collector that was previously set to run, subject to the existing approval and environment gates.

If the build fails, the popup provides a log path. A Grafana build may fail because Docker cannot resolve or reach `registry.npmjs.org` for the ExcelJS dependency. Check the log for the registry and ask lab IT about network access. If the full project is already up and you only need UI code changes, run `docker compose up -d --build --no-deps ui` from the project root to avoid rebuilding Grafana.
