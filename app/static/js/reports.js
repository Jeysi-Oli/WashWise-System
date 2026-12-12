/*
SCRIPT: app/static/js/reports.js
DESCRIPTION: Handle date normalization, quick range presets, dual Excel/CSV
             export cooldowns, and 100% reconciled, pagination-safe
             Print / Save PDF preparation for WashWise Reports.
*/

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

    /**
     * Formats the current clock in Philippine Standard Time (Asia/Manila)
     * so the printed letterhead reflects the exact moment the document was printed.
     */
    function formatCurrentPhtTimestamp() {
        try {
            const formatted = new Intl.DateTimeFormat("en-US", {
                timeZone: "Asia/Manila",
                month: "long",
                day: "2-digit",
                year: "numeric",
                hour: "2-digit",
                minute: "2-digit",
                hour12: true,
            }).format(new Date());
            return `${formatted} PHT`;
        } catch (_err) {
            return new Date().toLocaleString("en-PH");
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const filterForm = $("reportFilterForm");
        const startInput = $("start_date");
        const endInput = $("end_date");
        const applyBtn = $("applyFiltersBtn");
        const printBtn = $("printReportBtn");
        const printGeneratedAtEl = $("printGeneratedAt");
        const reportTable = $("reportTable");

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
                const start = new Date(
                    today.getFullYear(),
                    today.getMonth(),
                    today.getDate()
                );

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
        // 3. DUAL EXPORT COOLDOWN FEEDBACK (EXCEL .XLSX & RAW CSV)
        // =====================================================================
        document.querySelectorAll("[data-export-btn]").forEach((btn) => {
            const originalHtml = btn.innerHTML;
            const busyText = btn.dataset.busyText || "Exporting...";

            btn.addEventListener("click", (e) => {
                if (btn.classList.contains("is-busy")) {
                    e.preventDefault();
                    return;
                }

                btn.classList.add("is-busy");
                btn.setAttribute("aria-busy", "true");
                btn.textContent = busyText;

                // Restore original icon + label once browser starts the file download
                window.setTimeout(() => {
                    btn.classList.remove("is-busy");
                    btn.removeAttribute("aria-busy");
                    btn.innerHTML = originalHtml;
                }, 1800);
            });
        });

        // =====================================================================
        // 4. RECONCILED & PAGINATION-SAFE PRINT / SAVE PDF ENGINE
        // =====================================================================
        let isPrintModeActive = false;
        let rowSnapshots = [];

        /**
         * Temporarily un-paginates #reportTable and reveals every authoritative
         * row from the active server filters (bypassing ephemeral screen-only
         * search text) so the printed table always reconciles 100% with the
         * 4 KPI cards, Total Records header, and Grand Total footer row.
         */
        function prepareTableForPrint() {
            if (printGeneratedAtEl) {
                printGeneratedAtEl.textContent = formatCurrentPhtTimestamp();
            }

            // Guard prevents beforeprint from overwriting snapshots captured on click
            if (isPrintModeActive) return;
            isPrintModeActive = true;
            document.body.classList.add("is-printing-report");

            if (!reportTable) return;
            const tbody = reportTable.querySelector("tbody");
            if (!tbody) return;

            const allRows = Array.from(tbody.querySelectorAll("tr"));
            rowSnapshots = [];

            allRows.forEach((row) => {
                // Capture exact screen state (pagination + active search) for clean restore
                rowSnapshots.push({
                    row,
                    prevDisplay: row.style.display,
                    prevHidden: row.hidden,
                });

                if (row.classList.contains("table-no-match")) {
                    row.hidden = true;
                    row.style.display = "none";
                    row.classList.remove("print-unpaginated-row");
                    return;
                }

                row.hidden = false;
                row.style.display = "";
                row.classList.add("print-unpaginated-row");
            });
        }

        /**
         * Restores the exact 10-row screen pagination and live search state
         * immediately after the Print dialog closes.
         */
        function restoreTableAfterPrint() {
            if (!isPrintModeActive) return;

            rowSnapshots.forEach(({ row, prevDisplay, prevHidden }) => {
                row.classList.remove("print-unpaginated-row");
                row.hidden = prevHidden;
                row.style.display = prevDisplay;
            });

            rowSnapshots = [];
            document.body.classList.remove("is-printing-report");
            isPrintModeActive = false;
        }

        // Works for both the Print / Save PDF button and native Ctrl + P shortcut
        window.addEventListener("beforeprint", prepareTableForPrint);
        window.addEventListener("afterprint", restoreTableAfterPrint);

        if (printBtn) {
            printBtn.addEventListener("click", () => {
                prepareTableForPrint();
                window.print();
            });
        }
    });
})();