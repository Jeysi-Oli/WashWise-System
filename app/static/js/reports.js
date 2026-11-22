/* ==========================================================================
   MODULE: app/static/js/reports.js
   DESCRIPTION: Client-side controller for the Owner Reports & Logs hub.
                Provides 1-click local date range presets (Today, Last 7 Days,
                Last 30 Days), automatic date-order normalization on submit,
                and double-click cooldown feedback for CSV exports.
   ========================================================================== */

(() => {
    "use strict";

    /**
     * Formats a JavaScript Date object into local YYYY-MM-DD (avoids UTC shift).
     */
    function toLocalIsoDate(dateObj) {
        const year = dateObj.getFullYear();
        const month = String(dateObj.getMonth() + 1).padStart(2, "0");
        const day = String(dateObj.getDate()).padStart(2, "0");
        return `${year}-${month}-${day}`;
    }

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const filterForm = $("reportFilterForm");
        const startInput = $("start_date");
        const endInput = $("end_date");
        const applyBtn = $("applyFiltersBtn");
        const exportBtn = $("exportCsvBtn");

        // =====================================================================
        // 1. DATE ORDER NORMALIZATION & SUBMIT LOCK
        // =====================================================================
        if (filterForm) {
            filterForm.addEventListener("submit", () => {
                if (startInput && endInput && startInput.value && endInput.value) {
                    if (startInput.value > endInput.value) {
                        const temp = startInput.value;
                        startInput.value = endInput.value;
                        endInput.value = temp;
                    }
                }

                if (applyBtn) {
                    applyBtn.disabled = true;
                    applyBtn.classList.add("is-busy");
                    applyBtn.textContent = "Applying...";
                }
            });
        }

        // =====================================================================
        // 2. 1-CLICK QUICK DATE RANGE PRESETS (TODAY / 7D / 30D)
        // =====================================================================
        document.querySelectorAll("[data-quick-range]").forEach((btn) => {
            btn.addEventListener("click", () => {
                if (!startInput || !endInput || !filterForm) return;

                const preset = btn.dataset.quickRange;
                const today = new Date();
                const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());

                if (preset === "7d") {
                    start.setDate(start.getDate() - 6);
                } else if (preset === "30d") {
                    start.setDate(start.getDate() - 29);
                }

                startInput.value = toLocalIsoDate(start);
                endInput.value = toLocalIsoDate(today);

                if (typeof filterForm.requestSubmit === "function") {
                    filterForm.requestSubmit();
                } else {
                    filterForm.submit();
                }
            });
        });

        // =====================================================================
        // 3. CSV EXPORT COOLDOWN FEEDBACK (PREVENTS ACCIDENTAL DOUBLE DOWNLOADS)
        // =====================================================================
        if (exportBtn) {
            const originalHtml = exportBtn.innerHTML;

            exportBtn.addEventListener("click", (e) => {
                if (exportBtn.classList.contains("is-busy")) {
                    e.preventDefault();
                    return;
                }

                exportBtn.classList.add("is-busy");
                exportBtn.textContent = "Exporting CSV...";

                // Restore button after browser initiates the file download
                setTimeout(() => {
                    exportBtn.classList.remove("is-busy");
                    exportBtn.innerHTML = originalHtml;
                }, 1500);
            });
        }
    });
})();