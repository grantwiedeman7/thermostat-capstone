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
            row.hidden = !row.textContent.toLowerCase().includes(query);
        });
    });
}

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
