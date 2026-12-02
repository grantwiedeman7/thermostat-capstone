// Browser-only behavior: search the report and update verification progress.
// Approval and collector control still go through protected Flask POST routes.
const searchInput = document.getElementById("search");
const resultRows = document.querySelectorAll("#results-table .result");
const progressText = document.getElementById("progress");
const feedCheckForm = document.getElementById("feed-check-form");
const feedSpinner = document.getElementById("feed-spinner");
const selectAllVerified = document.getElementById("select-all-verified");
const verifiedCheckboxes = document.querySelectorAll("#results-table input[type='checkbox'][name='mac']");
const selectionCount = document.getElementById("selection-count");
const tileButtons = document.querySelectorAll(".task-tile[data-panel]");
const panels = document.querySelectorAll(".detail-panel");

function showPanel(panelId, scroll = false) {
    const selectedPanel = document.getElementById(panelId);
    if (!selectedPanel || !selectedPanel.classList.contains("detail-panel")) return;
    panels.forEach(panel => { panel.hidden = panel !== selectedPanel; });
    tileButtons.forEach(button => {
        button.setAttribute("aria-expanded", String(button.dataset.panel === panelId));
    });
    sessionStorage.setItem("collector-center-panel", panelId);
    if (scroll) selectedPanel.scrollIntoView({ behavior: "smooth", block: "start" });
}

tileButtons.forEach(button => button.addEventListener("click", () => {
    showPanel(button.dataset.panel, true);
}));
const initialPanel = new URLSearchParams(window.location.search).get("source") === "preview"
    ? "results" : sessionStorage.getItem("collector-center-panel");
if (initialPanel) showPanel(initialPanel);

function updateSelectionCount() {
    if (!selectionCount) return;
    const selected = Array.from(verifiedCheckboxes).filter(checkbox => checkbox.checked).length;
    selectionCount.textContent = `${selected} of ${verifiedCheckboxes.length} verified selected`;
}

if (selectAllVerified) {
    selectAllVerified.addEventListener("click", () => {
        verifiedCheckboxes.forEach(checkbox => { checkbox.checked = true; });
        updateSelectionCount();
    });
}
verifiedCheckboxes.forEach(checkbox => checkbox.addEventListener("change", updateSelectionCount));
updateSelectionCount();

if (feedCheckForm && feedSpinner) {
    feedCheckForm.addEventListener("submit", event => {
        event.preventDefault();
        feedSpinner.hidden = false;
        feedCheckForm.querySelector("button").disabled = true;

        // Give the browser a moment to draw the spinner before navigating.
        window.requestAnimationFrame(() => {
            window.setTimeout(() => feedCheckForm.submit(), 50);
        });
    });
}

if (searchInput) {
    searchInput.addEventListener("input", () => {
        const query = searchInput.value.trim().toLowerCase();
        resultRows.forEach(row => {
            const values = Array.from(row.cells).slice(0, -1).map(cell => cell.textContent).join(" ");
            row.hidden = !values.toLowerCase().includes(query);
        });
    });
}

document.querySelectorAll(".test-connection").forEach(button => {
    button.addEventListener("click", async () => {
        const cell = button.closest("td");
        const spinner = cell.querySelector(".spinner");
        const result = cell.querySelector(".connection-result");
        button.disabled = true;
        spinner.hidden = false;
        result.textContent = "Testing…";
        result.dataset.status = "";
        try {
            const response = await fetch(button.dataset.url, {
                method: "POST",
                body: new URLSearchParams({
                    csrf: button.closest("form").elements.csrf.value,
                    row: button.dataset.row,
                    ip: button.dataset.ip
                }),
                signal: AbortSignal.timeout(8000)
            });
            const data = await response.json();
            result.textContent = data.message;
            result.dataset.status = data.status || "error";
        } catch {
            result.textContent = "Connection test could not finish.";
            result.dataset.status = "error";
        } finally {
            button.disabled = false;
            spinner.hidden = true;
        }
    });
});

async function updateProgress() {
    if (!progressText) return;

    try {
        const response = await fetch("/progress");
        if (!response.ok) throw new Error("Progress is unavailable");

        const progress = await response.json();
        const done = progress.done || 0;
        const total = progress.total || 0;
        const state = progress.state || "idle";
        progressText.textContent = `${done}/${total} — ${state} ${progress.error || ""}`;
        const tileStatus = document.getElementById("verify-tile-status");
        if (tileStatus) tileStatus.textContent = `${done}/${total} checked · ${state}`;

        if (state === "complete" &&
            String(progress.finished_at) !== progressText.dataset.finishedAt) {
            window.location.reload();
        }
    } catch (error) {
        progressText.textContent = "Unable to refresh verification progress.";
    }
}

if (progressText) {
    window.setInterval(updateProgress, 2000);
}
