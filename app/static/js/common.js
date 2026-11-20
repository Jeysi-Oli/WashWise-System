/* ==========================================================================
   MODULE: app/static/js/common.js
   DESCRIPTION: Global UI controller for WashWise.
                Handles anti-flash sidebar transitions, live clock, mutually
                exclusive topbar dropdowns, signature-based notification
                clearing, table search, centered toast auto-dismissal,
                clickable machine cards, live Change (Sukli) computation,
                and the digital E-Receipt modal.
   ========================================================================== */

(function () {
    "use strict";

    const $ = (id) => document.getElementById(id);
    const rootElement = document.documentElement;

    /**
     * Safely reads a value from Web Storage without throwing in restricted modes.
     */
    function safeStorageGet(storage, key) {
        try {
            return storage.getItem(key);
        } catch (err) {
            return null;
        }
    }

    /**
     * Safely writes a value to Web Storage without throwing in restricted modes.
     */
    function safeStorageSet(storage, key, value) {
        try {
            storage.setItem(key, value);
        } catch (err) {
            // Ignore storage quota or privacy-mode errors gracefully
        }
    }

    // Expose lightweight shared utilities for page-specific scripts
    window.WashWise = Object.assign(window.WashWise || {}, {
        getCsrfToken: () => {
            const meta = document.querySelector('meta[name="csrf-token"]');
            return meta ? meta.getAttribute("content") || "" : "";
        },
    });

    if (safeStorageGet(window.localStorage, "sidebarCollapsed") === "true") {
        rootElement.classList.add("sidebar-is-collapsed");
    }

    document.addEventListener("DOMContentLoaded", () => {
        // Enable CSS sidebar width transitions only after initial paint completes
        requestAnimationFrame(() => {
            requestAnimationFrame(() => {
                rootElement.classList.add("sidebar-ready");
            });
        });

        // =====================================================================
        // 1. LIVE DATE AND TIME (TOPBAR)
        // =====================================================================
        const headerDate = $("headerDate");
        const headerTime = $("headerTime");

        function updateClock() {
            const now = new Date();
            if (headerDate) {
                headerDate.textContent = now.toLocaleDateString("en-PH", {
                    weekday: "short",
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                });
            }
            if (headerTime) {
                headerTime.textContent = now.toLocaleTimeString("en-PH", {
                    hour: "numeric",
                    minute: "2-digit",
                    hour12: true,
                });
            }
        }

        if (headerDate || headerTime) {
            updateClock();
            setInterval(updateClock, 1000);
        }

        // =====================================================================
        // 2. SIDEBAR TOGGLE (DESKTOP COLLAPSE & MOBILE DRAWER)
        // =====================================================================
        const sidebarToggleBtn = $("sidebarToggleBtn");
        const mainSidebar = $("mainSidebar");
        const hamburgerBtn = $("hamburgerBtn");
        const sidebarBackdrop = $("sidebarBackdrop");

        if (sidebarToggleBtn && mainSidebar) {
            const syncSidebarAria = () => {
                const collapsed = rootElement.classList.contains("sidebar-is-collapsed");
                sidebarToggleBtn.setAttribute("aria-expanded", String(!collapsed));
            };

            syncSidebarAria();
            sidebarToggleBtn.addEventListener("click", () => {
                rootElement.classList.add("sidebar-ready");
                const willCollapse = !rootElement.classList.contains("sidebar-is-collapsed");
                rootElement.classList.toggle("sidebar-is-collapsed", willCollapse);
                safeStorageSet(window.localStorage, "sidebarCollapsed", String(willCollapse));
                syncSidebarAria();
            });
        }

        function setMobileSidebar(open) {
            if (!mainSidebar) return;
            mainSidebar.classList.toggle("open", open);
            if (sidebarBackdrop) sidebarBackdrop.hidden = !open;
            if (hamburgerBtn) hamburgerBtn.setAttribute("aria-expanded", String(open));
        }

        if (hamburgerBtn && mainSidebar) {
            hamburgerBtn.addEventListener("click", () => {
                setMobileSidebar(!mainSidebar.classList.contains("open"));
            });
            if (sidebarBackdrop) {
                sidebarBackdrop.addEventListener("click", () => setMobileSidebar(false));
            }
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") setMobileSidebar(false);
            });
        }

        // =====================================================================
        // 3. MUTUALLY EXCLUSIVE TOPBAR DROPDOWNS & SMART NOTIFICATION CLEARING
        // =====================================================================
        const registeredDropdowns = [];

        function closeOtherDropdowns(exceptDropdown) {
            registeredDropdowns.forEach(({ btn, dropdown }) => {
                if (dropdown !== exceptDropdown && !dropdown.hidden) {
                    dropdown.hidden = true;
                    btn.setAttribute("aria-expanded", "false");
                }
            });
        }

        function setupDropdown(btnId, dropdownId) {
            const btn = $(btnId);
            const dropdown = $(dropdownId);
            if (!btn || !dropdown) return;

            registeredDropdowns.push({ btn, dropdown });

            btn.addEventListener("click", (e) => {
                e.stopPropagation();
                const willOpen = dropdown.hidden;
                if (willOpen) closeOtherDropdowns(dropdown);
                dropdown.hidden = !willOpen;
                btn.setAttribute("aria-expanded", String(willOpen));
            });

            document.addEventListener("click", (e) => {
                if (!dropdown.contains(e.target) && !btn.contains(e.target)) {
                    dropdown.hidden = true;
                    btn.setAttribute("aria-expanded", "false");
                }
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") {
                    dropdown.hidden = true;
                    btn.setAttribute("aria-expanded", "false");
                }
            });
        }

        setupDropdown("notifBtn", "notifDropdown");
        setupDropdown("profileBtn", "profileDropdown");

        const notifWrap = $("notifWrap");
        const notifClear = $("notifClear");
        const notifList = $("notifList");
        const notifBadge = $("notifBadge");

        function renderEmptyNotifications() {
            if (notifList) {
                notifList.textContent = "";
                const emptyMsg = document.createElement("p");
                emptyMsg.className = "notif-empty";
                emptyMsg.textContent = "No notifications right now.";
                notifList.appendChild(emptyMsg);
            }
            if (notifBadge) {
                notifBadge.textContent = "0";
                notifBadge.hidden = true;
            }
        }

        if (notifWrap && notifList) {
            const currentSig = notifWrap.dataset.notifSig || "";
            const clearedSig = safeStorageGet(window.sessionStorage, "ww_cleared_notif_sig");

            // Keep previously cleared notifications hidden until new events change the feed signature
            if (currentSig && clearedSig === currentSig) {
                renderEmptyNotifications();
            }

            if (notifClear) {
                notifClear.addEventListener("click", (e) => {
                    e.stopPropagation();
                    if (currentSig) {
                        safeStorageSet(window.sessionStorage, "ww_cleared_notif_sig", currentSig);
                    }
                    renderEmptyNotifications();
                });
            }
        }

        // =====================================================================
        // 4. AUTO-DISMISSING TOP-CENTER TOAST NOTIFICATIONS
        // =====================================================================
        const toasts = document.querySelectorAll("#toastStack .alert");
        toasts.forEach((toast, idx) => {
            setTimeout(() => {
                toast.classList.add("is-hiding");
                setTimeout(() => toast.remove(), 350);
            }, 3800 + idx * 400);
        });

        // =====================================================================
        // 5. LIVE TABLE SEARCH FILTER
        // =====================================================================
        document.querySelectorAll("[data-filter-table]").forEach((searchInput) => {
            const table = $(searchInput.dataset.filterTable);
            if (!table) return;

            const rows = table.querySelectorAll("tbody tr:not(.table-empty-row):not(.table-no-match)");
            const noMatchRow = table.querySelector(".table-no-match");

            searchInput.addEventListener("input", () => {
                const query = searchInput.value.trim().toLowerCase();
                let visibleCount = 0;

                rows.forEach((row) => {
                    const isMatch = row.textContent.toLowerCase().includes(query);
                    row.hidden = !isMatch;
                    if (isMatch) visibleCount++;
                });

                if (noMatchRow) {
                    noMatchRow.hidden = !(rows.length > 0 && visibleCount === 0);
                }
            });
        });

        // =====================================================================
        // 6. INTERACTIVE CLICKABLE MACHINE STATUS CARDS (DASHBOARD)
        // =====================================================================
        const machineCards = document.querySelectorAll("#machineGrid .machine-card");
        machineCards.forEach((card) => {
            const key = "ww_" + card.dataset.machineId;
            const badge = card.querySelector(".machine-badge");

            const applyMachineState = (inUse) => {
                card.classList.toggle("is-running", inUse);
                card.setAttribute("aria-pressed", String(inUse));
                if (badge) {
                    badge.textContent = inUse ? "In Use" : "Available";
                    badge.className = "machine-badge " + (inUse ? "running" : "idle");
                }
            };

            applyMachineState(safeStorageGet(window.localStorage, key) === "true");

            const toggleState = () => {
                const nextState = !card.classList.contains("is-running");
                safeStorageSet(window.localStorage, key, String(nextState));
                applyMachineState(nextState);
            };

            card.addEventListener("click", toggleState);
            card.addEventListener("keydown", (e) => {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    toggleState();
                }
            });
        });

        // =====================================================================
        // 7. PAYMENT METHOD, AMOUNT TENDERED & LIVE CHANGE (SUKLI) CONTROLLER
        // =====================================================================
        const orderSelect = $("order_id");
        const methodSelect = $("payment_method");
        const tenderedInput = $("amount_tendered");
        const changeDisplay = $("change_display");
        const referenceInput = $("transaction_reference");
        const refHint = $("refHint");

        if (methodSelect && referenceInput) {
            const getSelectedOrderAmount = () => {
                if (!orderSelect || orderSelect.selectedIndex < 0) return 0;
                const opt = orderSelect.options[orderSelect.selectedIndex];
                return parseFloat(opt.dataset.amount) || 0;
            };

            const computeChange = () => {
                if (!tenderedInput || !changeDisplay) return;
                const due = getSelectedOrderAmount();
                let tendered = parseFloat(tenderedInput.value);

                if (Number.isNaN(tendered) || tendered < 0) {
                    tendered = 0;
                }

                if (due > 0) {
                    tenderedInput.min = due.toFixed(2);
                }

                const diff = tendered - due;
                if (due > 0 && tendered >= due) {
                    changeDisplay.value =
                        "₱" +
                        diff.toLocaleString("en-PH", {
                            minimumFractionDigits: 2,
                            maximumFractionDigits: 2,
                        });
                } else if (due > 0 && tendered > 0 && tendered < due) {
                    changeDisplay.value = "Insufficient";
                } else {
                    changeDisplay.value = "₱0.00";
                }
            };

            const updatePaymentFields = () => {
                const val = methodSelect.value;
                const due = getSelectedOrderAmount();
                const isEwallet = ["gcash", "maya"].includes(val);

                referenceInput.required = isEwallet;
                if (val === "cash") {
                    referenceInput.value = "";
                    referenceInput.disabled = true;
                    referenceInput.placeholder = "Not needed for Cash";
                    if (refHint) refHint.textContent = "not needed";
                    if (tenderedInput) {
                        tenderedInput.readOnly = false;
                        if (!tenderedInput.value && due > 0) {
                            tenderedInput.value = due.toFixed(2);
                        }
                    }
                } else if (isEwallet) {
                    referenceInput.disabled = false;
                    referenceInput.placeholder = `Enter ${val.toUpperCase()} Reference No.`;
                    if (refHint) refHint.textContent = "required";
                    // Auto-fill exact order total for e-wallet payments
                    if (tenderedInput && due > 0) {
                        tenderedInput.value = due.toFixed(2);
                        tenderedInput.readOnly = true;
                    }
                } else {
                    referenceInput.disabled = false;
                    referenceInput.placeholder = "Select payment method first";
                    if (refHint) refHint.textContent = "GCash / Maya";
                    if (tenderedInput) tenderedInput.readOnly = false;
                }
                computeChange();
            };

            if (orderSelect) {
                orderSelect.addEventListener("change", () => {
                    const due = getSelectedOrderAmount();
                    if (tenderedInput && due > 0) {
                        tenderedInput.value = due.toFixed(2);
                    }
                    updatePaymentFields();
                });
            }

            if (tenderedInput) {
                tenderedInput.addEventListener("input", computeChange);
            }

            methodSelect.addEventListener("change", updatePaymentFields);
            updatePaymentFields();
        }

        // =====================================================================
        // 8. DIGITAL E-RECEIPT MODAL CONTROLLER (VIEW-ONLY)
        // =====================================================================
        const receiptModal = $("eReceiptModal");
        const closeReceiptBtn = $("closeReceiptModal");

        if (receiptModal) {
            const closeReceiptModal = () => {
                receiptModal.hidden = true;
            };

            document.querySelectorAll(".view-receipt-btn").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const setText = (id, value) => {
                        const el = $(id);
                        if (el) el.textContent = value;
                    };

                    setText("rcptId", btn.dataset.receiptId || "—");
                    setText("rcptOrderNum", btn.dataset.orderNum || "—");
                    setText("rcptDate", btn.dataset.date || "—");
                    setText("rcptCustomer", btn.dataset.customer || "—");
                    setText("rcptPhone", btn.dataset.phone || "—");
                    setText("rcptService", btn.dataset.service || "—");
                    setText("rcptWeight", btn.dataset.weight || "—");
                    setText("rcptMethod", btn.dataset.method || "—");
                    setText("rcptRef", btn.dataset.ref || "N/A");
                    setText("rcptCashier", btn.dataset.cashier || "Staff");
                    setText("rcptAmount", btn.dataset.amount || "₱0.00");

                    receiptModal.hidden = false;
                });
            });

            if (closeReceiptBtn) {
                closeReceiptBtn.addEventListener("click", closeReceiptModal);
            }

            receiptModal.addEventListener("click", (e) => {
                if (e.target === receiptModal) closeReceiptModal();
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape" && !receiptModal.hidden) {
                    closeReceiptModal();
                }
            });
        }
    });
})();