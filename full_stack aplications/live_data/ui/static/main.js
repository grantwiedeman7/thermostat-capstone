// Browser-only behavior: search the roster and show feed check activity.
// Approval and collector control still go through protected Flask POST routes.
const searchInput = document.getElementById("search");
const resultRows = document.querySelectorAll("#results-table .result");
const feedCheckForm = document.getElementById("feed-check-form");
const feedSpinner = document.getElementById("feed-spinner");
const tileButtons = document.querySelectorAll(".task-tile[data-panel]");
const panels = document.querySelectorAll(".detail-panel");
const approveAll = document.getElementById("approve-all");
const approvalCheckboxes = [...document.querySelectorAll("#results-table input[name='mac']")];
const approvalSelectionCount = document.getElementById("approval-selection-count");

function updateApprovalSelection() {
    if (!approveAll) return;
    approveAll.disabled = approvalCheckboxes.length === 0;
    const selected = approvalCheckboxes.filter(checkbox => checkbox.checked).length;
    approvalSelectionCount.textContent = `${selected} of ${approvalCheckboxes.length} eligible units selected`;
}

approveAll?.addEventListener("click", () => {
    approvalCheckboxes.forEach(checkbox => { checkbox.checked = true; });
    updateApprovalSelection();
    approveAll.form.requestSubmit();
});
approvalCheckboxes.forEach(checkbox => checkbox.addEventListener("change", updateApprovalSelection));
updateApprovalSelection();
const lastFeedCheck = document.getElementById("last-feed-check");

if (lastFeedCheck) {
    const checkedAt = new Date(Number(lastFeedCheck.dataset.epoch) * 1000);
    if (Number.isFinite(checkedAt.getTime())) {
        const date = checkedAt.toLocaleDateString("en-US", {
            weekday: "long", month: "long", day: "numeric", year: "numeric"
        });
        const time = checkedAt.toLocaleTimeString("en-US", {
            hour: "numeric", minute: "2-digit"
        });
        lastFeedCheck.dateTime = checkedAt.toISOString();
        lastFeedCheck.textContent = `${date} at ${time} (local time)`;
    }
}

function showPanel(panelId, scroll = false) {
    const selectedPanel = document.getElementById(panelId);
    if (!selectedPanel || !selectedPanel.classList.contains("detail-panel")) return;
    panels.forEach(panel => { panel.hidden = panel !== selectedPanel; });
    tileButtons.forEach(button => {
        button.setAttribute("aria-expanded", String(button.dataset.panel === panelId));
    });
    sessionStorage.setItem("collector-center-panel", panelId);
    if (panelId === "collection") refreshReadingStorage();
    if (scroll) selectedPanel.scrollIntoView({ behavior: "smooth", block: "start" });
}

tileButtons.forEach(button => button.addEventListener("click", () => {
    showPanel(button.dataset.panel, true);
}));
const returnSource = new URLSearchParams(window.location.search).get("source");
const initialPanel = { preview: "results", readings: "collection" }[returnSource]
    || sessionStorage.getItem("collector-center-panel");
if (initialPanel) showPanel(initialPanel);

async function refreshReadingStorage() {
    const summary = document.getElementById("reading-storage");
    if (!summary) return;
    try {
        const response = await fetch(summary.dataset.url, { cache: "no-store" });
        if (!response.ok) throw new Error();
        const storage = await response.json();
        const mib = (storage.bytes / 1024 ** 2).toLocaleString(undefined, { maximumFractionDigits: 2 });
        const dates = storage.count ? ` · Oldest ${storage.oldest} · Newest ${storage.newest}` : "";
        summary.textContent = `${storage.count.toLocaleString()} saved readings · ${mib} MiB allocated${dates}`;
    } catch {
        summary.textContent = "Reading storage is temporarily unavailable.";
    }
}

const deleteMode = document.getElementById("delete-mode");
if (deleteMode) {
    const dates = document.getElementById("delete-dates");
    function updateDeleteDates() {
        dates.hidden = dates.disabled = deleteMode.value === "all";
        dates.querySelectorAll("input").forEach(input => { input.required = !dates.disabled; });
    }
    deleteMode.addEventListener("change", updateDeleteDates);
    updateDeleteDates();
}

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
            row.hidden = !row.textContent.toLowerCase().includes(query);
        });
    });
}

const verifyForm = document.getElementById("verify-form");
const unitQueryPanel = document.getElementById("unit-query-panel");
const unitQueryForm = document.getElementById("unit-query-form");
const unitQueryTitle = document.getElementById("unit-query-title");
const unitNameForm = document.getElementById("unit-name-form");
const unitNameEditor = document.getElementById("unit-name-editor");
const unitQueryStatus = document.getElementById("unit-query-status");
const unitQueryOutput = document.getElementById("unit-query-output");
let selectedUnit = null;
let activeUnitQuery = null;

function resetUnitQuery() {
    activeUnitQuery?.abort();
    activeUnitQuery = null;
    unitQueryForm.querySelector('button[type="submit"]').disabled = false;
    unitQueryStatus.textContent = "";
    unitQueryOutput.textContent = "";
    unitQueryOutput.hidden = true;
}

document.querySelectorAll(".unit-link").forEach(button => {
    button.addEventListener("click", () => {
        resetUnitQuery();
        selectedUnit = button;
        resultRows.forEach(row => { row.hidden = row !== button.closest("tr"); });
        searchInput.disabled = true;
        unitQueryForm.elements.mac.value = button.dataset.mac;
        unitNameForm.elements.mac.value = button.dataset.mac;
        unitNameForm.elements.api_name.value = button.dataset.apiName;
        unitNameEditor.open = false;
        unitQueryTitle.textContent = button.textContent;
        unitQueryPanel.hidden = false;
        unitQueryTitle.focus();
    });
});

const editedUnitMac = new URLSearchParams(window.location.search).get("unit_mac");
if (editedUnitMac) {
    const unit = [...document.querySelectorAll(".unit-link")].find(button => button.dataset.mac === editedUnitMac);
    if (unit) {
        showPanel("results");
        unit.closest("details").open = true;
        unit.click();
    }
}

document.getElementById("show-all-units")?.addEventListener("click", () => {
    resetUnitQuery();
    unitQueryPanel.hidden = true;
    searchInput.disabled = false;
    searchInput.dispatchEvent(new Event("input"));
    if (selectedUnit?.closest("tr").hidden) searchInput.focus();
    else selectedUnit?.focus();
    selectedUnit = null;
});

unitQueryForm?.addEventListener("submit", async event => {
    event.preventDefault();
    resetUnitQuery();
    const request = new AbortController();
    activeUnitQuery = request;
    const submit = unitQueryForm.querySelector('button[type="submit"]');
    submit.disabled = true;
    unitQueryStatus.textContent = "Testing…";
    try {
        const response = await fetch(unitQueryForm.action, {
            method: "POST",
            body: new URLSearchParams(new FormData(unitQueryForm)),
            signal: request.signal
        });
        const data = await response.json();
        if (activeUnitQuery !== request) return;
        if (!response.ok) throw new Error(data.error || "Query failed.");
        unitQueryStatus.textContent = `HTTP ${data.status} · ${data.ip}${data.path}`;
        unitQueryOutput.textContent = data.output || "(Empty response)";
        unitQueryOutput.hidden = false;
    } catch (error) {
        if (activeUnitQuery === request) unitQueryStatus.textContent = error.message;
    } finally {
        if (activeUnitQuery === request) {
            activeUnitQuery = null;
            submit.disabled = false;
        }
    }
});

verifyForm?.addEventListener("submit", async event => {
    event.preventDefault();
    const submit = verifyForm.querySelector("button[type='submit']");
    const spinner = document.getElementById("verify-spinner");
    const status = document.getElementById("verify-status");
    const count = document.getElementById("verify-count");
    const body = new URLSearchParams(new FormData(verifyForm));
    submit.disabled = true;
    spinner.hidden = false;
    count.textContent = `0/${count.dataset.total}`;
    status.textContent = "Checking thermostats…";
    async function refreshCount() {
        try {
            const response = await fetch("/verify-progress", { cache: "no-store" });
            if (!response.ok) return;
            const progress = await response.json();
            if (progress.running && progress.total) {
                count.textContent = `${progress.done}/${progress.total}`;
            }
        } catch {
            // Keep the last count visible until the verification request finishes.
        }
    }
    const progressTimer = window.setInterval(refreshCount, 300);
    try {
        const response = await fetch(verifyForm.action, { method: "POST", body });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error);
        count.textContent = `${data.checked}/${data.checked}`;
        window.location.reload();
    } catch (error) {
        status.textContent = error.message || "Verification could not finish.";
        spinner.hidden = true;
        submit.disabled = false;
    } finally {
        window.clearInterval(progressTimer);
    }
});
