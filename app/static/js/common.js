/* ==========================================================================
   MODULE: app/static/js/common.js
   DESCRIPTION: Global UI engine for WashWise.
                Manages anti-flash sidebar transitions, upward minimalist
                Profile popover, offline Google avatar fallbacks, Sign Out
                confirmation modal, live clock, viewport-centered Global
                Search popover, role-scoped notification clearing, reusable
                10-row table pagination with URL ?q= deep-linking, live
                online/offline status indicator, and toast dismissal.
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
        // 1. OFFLINE IMAGE FALLBACK HANDLER (GOOGLE AVATARS -> LOCAL PROFILE.PNG)
        // =====================================================================
        document.querySelectorAll("img[data-fallback-src]").forEach((img) => {
            const applyFallback = () => {
                if (img.dataset.fallbackApplied === "1") return;
                const fallbackUrl = img.dataset.fallbackSrc;
                if (!fallbackUrl) return;
                img.dataset.fallbackApplied = "1";
                img.src = fallbackUrl;
            };

            img.addEventListener("error", applyFallback);
            // Catch images that already failed before DOMContentLoaded fired
            if (img.complete && img.naturalWidth === 0) {
                applyFallback();
            }
        });

        // =====================================================================
        // 2. LIVE DATE AND TIME (BORDERLESS TOPBAR CLOCK)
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
        // 3. LIVE ONLINE / OFFLINE STATUS INDICATOR (FOOTER)
        // =====================================================================
        const footerStatusWrap = $("footerStatusWrap");
        const footerStatusText = $("footerStatusText");

        function syncNetworkStatus() {
            if (!footerStatusWrap || !footerStatusText) return;
            const isOnline = navigator.onLine !== false;
            footerStatusWrap.classList.toggle("is-offline", !isOnline);
            footerStatusText.textContent = isOnline ? "System Online" : "Offline Mode (Local)";
        }

        syncNetworkStatus();
        window.addEventListener("online", syncNetworkStatus);
        window.addEventListener("offline", syncNetworkStatus);

        // =====================================================================
        // 4. SHARED OVERLAY REFERENCES & MUTUAL-EXCLUSION HELPERS
        // =====================================================================
        const sidebarToggleBtn = $("sidebarToggleBtn");
        const mainSidebar = $("mainSidebar");
        const hamburgerBtn = $("hamburgerBtn");
        const sidebarBackdrop = $("sidebarBackdrop");

        const profileWrap = $("sidebarProfileWrap");
        const profileMenuBtn = $("profileMenuBtn");
        const profilePopover = $("profilePopover");
        const popoverSignOutBtn = $("popoverSignOutBtn");

        const openSignOutBtn = $("openSignOutModalBtn");
        const signOutModal = $("signOutModal");
        const cancelSignOutBtn = $("cancelSignOutBtn");
        const confirmSignOutBtn = $("confirmSignOutBtn");

        const notifWrap = $("notifWrap");
        const notifBtn = $("notifBtn");
        const notifDropdown = $("notifDropdown");
        const notifClear = $("notifClear");
        const notifList = $("notifList");
        const notifBadge = $("notifBadge");

        const searchWrap = $("globalSearchWrap");
        const searchBox = $("globalSearchBox");
        const searchTrigger = $("globalSearchTrigger");
        const searchInput = $("globalSearchInput");
        const searchClear = $("globalSearchClear");
        const searchDropdown = $("globalSearchResults");
        const searchBody = $("globalSearchBody");

        function closeProfilePopover() {
            if (profilePopover && !profilePopover.hidden) {
                profilePopover.hidden = true;
                if (profileMenuBtn) profileMenuBtn.setAttribute("aria-expanded", "false");
            }
        }

        function closeNotifDropdown() {
            if (notifDropdown && !notifDropdown.hidden) {
                notifDropdown.hidden = true;
                if (notifBtn) notifBtn.setAttribute("aria-expanded", "false");
            }
        }

        function closeGlobalSearch(collapseIfEmpty = true) {
            if (searchDropdown) {
                searchDropdown.hidden = true;
            }
            if (collapseIfEmpty && searchBox && searchInput && !searchInput.value.trim()) {
                searchBox.classList.remove("is-open");
                if (searchTrigger) searchTrigger.setAttribute("aria-expanded", "false");
            }
        }

        function setMobileSidebar(open) {
            if (!mainSidebar) return;
            mainSidebar.classList.toggle("open", open);
            if (sidebarBackdrop) sidebarBackdrop.hidden = !open;
            if (hamburgerBtn) hamburgerBtn.setAttribute("aria-expanded", String(open));
            if (!open) closeProfilePopover();
        }

        // =====================================================================
        // 5. SIDEBAR TOGGLE (DESKTOP COLLAPSE & MOBILE DRAWER)
        // =====================================================================
        if (sidebarToggleBtn && mainSidebar) {
            const syncSidebarAria = () => {
                const collapsed = rootElement.classList.contains("sidebar-is-collapsed");
                sidebarToggleBtn.setAttribute("aria-expanded", String(!collapsed));
            };

            syncSidebarAria();
            sidebarToggleBtn.addEventListener("click", () => {
                closeProfilePopover();
                rootElement.classList.add("sidebar-ready");
                const willCollapse = !rootElement.classList.contains("sidebar-is-collapsed");
                rootElement.classList.toggle("sidebar-is-collapsed", willCollapse);
                safeStorageSet(window.localStorage, "sidebarCollapsed", String(willCollapse));
                syncSidebarAria();
            });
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
        // 6. MINIMALIST UPWARD PROFILE POPOVER & SIGN OUT CONFIRMATION MODAL
        // =====================================================================
        const openSignOutModal = () => {
            if (!signOutModal) return;
            closeProfilePopover();
            closeNotifDropdown();
            closeGlobalSearch(true);
            setMobileSidebar(false);
            signOutModal.hidden = false;
        };

        const closeSignOutModal = () => {
            if (!signOutModal) return;
            signOutModal.hidden = true;
        };

        if (profileMenuBtn && profilePopover) {
            profileMenuBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                const willOpen = profilePopover.hidden;
                if (willOpen) {
                    closeNotifDropdown();
                    closeGlobalSearch(true);
                }
                profilePopover.hidden = !willOpen;
                profileMenuBtn.setAttribute("aria-expanded", String(willOpen));
            });

            document.addEventListener("click", (e) => {
                if (profileWrap && !profileWrap.contains(e.target)) {
                    closeProfilePopover();
                }
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") closeProfilePopover();
            });
        }

        if (openSignOutBtn && signOutModal) {
            openSignOutBtn.addEventListener("click", openSignOutModal);
        }

        if (popoverSignOutBtn && signOutModal) {
            popoverSignOutBtn.addEventListener("click", openSignOutModal);
        }

        if (signOutModal) {
            if (cancelSignOutBtn) {
                cancelSignOutBtn.addEventListener("click", closeSignOutModal);
            }

            if (confirmSignOutBtn) {
                confirmSignOutBtn.addEventListener("click", () => {
                    confirmSignOutBtn.classList.add("is-busy");
                });
            }

            signOutModal.addEventListener("click", (e) => {
                if (e.target === signOutModal) closeSignOutModal();
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape" && !signOutModal.hidden) {
                    closeSignOutModal();
                }
            });
        }

        // =====================================================================
        // 7. NOTIFICATION BELL DROPDOWN & SPOTLIGHT GLOBAL SEARCH
        // =====================================================================
        if (notifBtn && notifDropdown) {
            notifBtn.addEventListener("click", (e) => {
                e.stopPropagation();
                const willOpen = notifDropdown.hidden;
                if (willOpen) {
                    closeProfilePopover();
                    closeGlobalSearch(true);
                }
                notifDropdown.hidden = !willOpen;
                notifBtn.setAttribute("aria-expanded", String(willOpen));
            });

            document.addEventListener("click", (e) => {
                if (!notifDropdown.contains(e.target) && !notifBtn.contains(e.target)) {
                    closeNotifDropdown();
                }
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") closeNotifDropdown();
            });
        }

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

        // --- Icon-Only Expandable Global Search (Viewport-Centered Results) ---
        if (searchWrap && searchBox && searchTrigger && searchInput && searchDropdown && searchBody) {
            let searchDebounceTimer = null;
            let searchAbortController = null;

            function showSearchMessage(message, isError = false) {
                searchBody.textContent = "";
                const msgEl = document.createElement("p");
                msgEl.className = isError ? "global-search-empty is-error" : "global-search-empty";
                msgEl.textContent = message;
                searchBody.appendChild(msgEl);
                searchDropdown.hidden = false;
            }

            function renderSearchGroup(label, items) {
                if (!Array.isArray(items) || items.length === 0) return null;

                const group = document.createElement("div");
                group.className = "global-search-group";

                const heading = document.createElement("div");
                heading.className = "global-search-group-label";
                heading.textContent = label;
                group.appendChild(heading);

                items.forEach((item) => {
                    const link = document.createElement("a");
                    link.className = "global-search-item";
                    link.href = item.url || "#";

                    const main = document.createElement("div");
                    main.className = "global-search-item-main";

                    const title = document.createElement("strong");
                    title.className = "global-search-item-title";
                    title.textContent = item.title || "";

                    const subtitle = document.createElement("span");
                    subtitle.className = "global-search-item-sub";
                    subtitle.textContent = item.subtitle || "";

                    main.appendChild(title);
                    main.appendChild(subtitle);

                    const badge = document.createElement("span");
                    badge.className = "global-search-item-badge";
                    badge.textContent = item.badge || "";

                    link.appendChild(main);
                    link.appendChild(badge);
                    group.appendChild(link);
                });

                return group;
            }

            async function executeGlobalSearch(rawQuery) {
                const trimmed = rawQuery.trim();
                if (!trimmed) {
                    searchDropdown.hidden = true;
                    return;
                }

                if (trimmed.length < 2) {
                    showSearchMessage("Type at least 2 characters to search.");
                    return;
                }

                if (searchAbortController) {
                    searchAbortController.abort();
                }
                const controller = new AbortController();
                searchAbortController = controller;

                showSearchMessage("Searching records...");

                try {
                    const response = await fetch(
                        `/api/global-search?q=${encodeURIComponent(trimmed)}`,
                        {
                            method: "GET",
                            headers: { Accept: "application/json" },
                            credentials: "same-origin",
                            signal: controller.signal,
                        }
                    );
                    if (!response.ok) {
                        throw new Error(`HTTP ${response.status}`);
                    }
                    const data = await response.json();

                    if (searchAbortController !== controller) return;

                    searchBody.textContent = "";
                    const groups = [
                        renderSearchGroup("Customers", data.customers),
                        renderSearchGroup("Orders", data.orders),
                        renderSearchGroup("Payments", data.payments),
                    ].filter(Boolean);

                    if (groups.length === 0) {
                        showSearchMessage(`No results found for "${trimmed}".`);
                        return;
                    }

                    groups.forEach((grp) => searchBody.appendChild(grp));
                    searchDropdown.hidden = false;
                } catch (err) {
                    if (err.name === "AbortError") return;
                    console.error("[GlobalSearch] Request failed:", err);
                    showSearchMessage("Unable to search records right now.", true);
                }
            }

            function syncClearBtn() {
                if (searchClear) {
                    searchClear.hidden = searchInput.value.length === 0;
                }
            }

            searchTrigger.addEventListener("click", (e) => {
                e.stopPropagation();
                closeNotifDropdown();
                closeProfilePopover();

                const isOpen = searchBox.classList.contains("is-open");
                if (!isOpen) {
                    searchBox.classList.add("is-open");
                    searchTrigger.setAttribute("aria-expanded", "true");
                    searchInput.focus();
                    if (searchInput.value.trim().length >= 2) {
                        executeGlobalSearch(searchInput.value);
                    }
                } else if (!searchInput.value.trim()) {
                    closeGlobalSearch(true);
                } else {
                    searchInput.focus();
                }
            });

            searchInput.addEventListener("focus", () => {
                closeNotifDropdown();
                closeProfilePopover();
                searchBox.classList.add("is-open");
                searchTrigger.setAttribute("aria-expanded", "true");
            });

            searchInput.addEventListener("input", () => {
                syncClearBtn();
                clearTimeout(searchDebounceTimer);

                const val = searchInput.value.trim();
                if (!val) {
                    if (searchAbortController) searchAbortController.abort();
                    searchDropdown.hidden = true;
                    return;
                }

                searchDebounceTimer = setTimeout(() => {
                    executeGlobalSearch(val);
                }, 240);
            });

            if (searchClear) {
                searchClear.addEventListener("click", (e) => {
                    e.stopPropagation();
                    if (searchAbortController) searchAbortController.abort();
                    searchInput.value = "";
                    syncClearBtn();
                    searchDropdown.hidden = true;
                    searchInput.focus();
                });
            }

            // Treat clicks inside either the topbar input or the viewport-centered popover as inside
            document.addEventListener("click", (e) => {
                if (!searchWrap.contains(e.target) && !searchDropdown.contains(e.target)) {
                    closeGlobalSearch(true);
                }
            });

            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") {
                    if (document.activeElement === searchInput) {
                        searchInput.blur();
                    }
                    closeGlobalSearch(true);
                }
            });
        }

        // =====================================================================
        // 8. AUTO-DISMISSING TOP-CENTER TOAST NOTIFICATIONS
        // =====================================================================
        const toasts = document.querySelectorAll("#toastStack .alert");
        toasts.forEach((toast, idx) => {
            setTimeout(() => {
                toast.classList.add("is-hiding");
                setTimeout(() => toast.remove(), 350);
            }, 3800 + idx * 400);
        });

        // =====================================================================
        // 9. REUSABLE 10-ROW TABLE PAGINATION + LIVE SEARCH + ?q= DEEP-LINKING
        // =====================================================================
        const urlSearchQuery = (new URLSearchParams(window.location.search).get("q") || "").trim();
        let deepLinkApplied = false;

        function initSearchablePaginatedTable(table, searchInputEl) {
            if (!table || table.dataset.wwTableBound === "1") return;
            table.dataset.wwTableBound = "1";

            const tbody = table.querySelector("tbody");
            if (!tbody) return;

            const allDataRows = Array.from(
                tbody.querySelectorAll("tr:not(.table-empty-row):not(.table-no-match)")
            );
            const noMatchRow = tbody.querySelector(".table-no-match");

            const parsedPageSize = parseInt(table.dataset.pageSize || "10", 10);
            const pageSize = Number.isNaN(parsedPageSize) || parsedPageSize <= 0 ? 10 : parsedPageSize;

            let currentPage = 1;
            let filteredRows = allDataRows.slice();

            // Create pagination footer directly below the table wrapper container
            const tableContainer = table.closest(".table-wrap, .table-card") || table;
            const paginationBar = document.createElement("div");
            paginationBar.className = "table-pagination";
            paginationBar.setAttribute("aria-label", "Table pagination");
            paginationBar.hidden = true;

            const infoSpan = document.createElement("span");
            infoSpan.className = "pagination-info";

            const controlsWrap = document.createElement("div");
            controlsWrap.className = "pagination-controls";

            paginationBar.appendChild(infoSpan);
            paginationBar.appendChild(controlsWrap);
            tableContainer.insertAdjacentElement("afterend", paginationBar);

            function buildPageList(totalPages, activePage) {
                if (totalPages <= 7) {
                    return Array.from({ length: totalPages }, (_, i) => i + 1);
                }
                const pages = [1];
                const start = Math.max(2, activePage - 1);
                const end = Math.min(totalPages - 1, activePage + 1);

                if (start > 2) pages.push("ellipsis");
                for (let p = start; p <= end; p++) pages.push(p);
                if (end < totalPages - 1) pages.push("ellipsis");
                pages.push(totalPages);
                return pages;
            }

            function renderTablePage() {
                const totalMatched = filteredRows.length;
                const totalPages = Math.max(1, Math.ceil(totalMatched / pageSize));
                if (currentPage > totalPages) currentPage = totalPages;
                if (currentPage < 1) currentPage = 1;

                const startIdx = (currentPage - 1) * pageSize;
                const endIdx = startIdx + pageSize;

                // Hide every data row first, then reveal only the active page slice
                allDataRows.forEach((row) => {
                    row.hidden = true;
                });

                filteredRows.slice(startIdx, endIdx).forEach((row) => {
                    row.hidden = false;
                });

                if (noMatchRow) {
                    noMatchRow.hidden = !(allDataRows.length > 0 && totalMatched === 0);
                }

                if (totalMatched === 0) {
                    paginationBar.hidden = true;
                    return;
                }

                const showStart = startIdx + 1;
                const showEnd = Math.min(endIdx, totalMatched);
                infoSpan.textContent = `Showing ${showStart}\u2013${showEnd} of ${totalMatched}`;

                controlsWrap.textContent = "";
                if (totalPages > 1) {
                    const prevBtn = document.createElement("button");
                    prevBtn.type = "button";
                    prevBtn.className = "page-btn";
                    prevBtn.textContent = "Prev";
                    prevBtn.disabled = currentPage <= 1;
                    prevBtn.addEventListener("click", () => {
                        if (currentPage > 1) {
                            currentPage--;
                            renderTablePage();
                        }
                    });
                    controlsWrap.appendChild(prevBtn);

                    buildPageList(totalPages, currentPage).forEach((entry) => {
                        if (entry === "ellipsis") {
                            const dots = document.createElement("span");
                            dots.className = "page-ellipsis";
                            dots.textContent = "\u2026";
                            controlsWrap.appendChild(dots);
                            return;
                        }
                        const numBtn = document.createElement("button");
                        numBtn.type = "button";
                        numBtn.className = entry === currentPage ? "page-btn is-active" : "page-btn";
                        numBtn.textContent = String(entry);
                        numBtn.setAttribute("aria-label", `Page ${entry}`);
                        if (entry === currentPage) {
                            numBtn.setAttribute("aria-current", "page");
                        }
                        numBtn.addEventListener("click", () => {
                            currentPage = entry;
                            renderTablePage();
                        });
                        controlsWrap.appendChild(numBtn);
                    });

                    const nextBtn = document.createElement("button");
                    nextBtn.type = "button";
                    nextBtn.className = "page-btn";
                    nextBtn.textContent = "Next";
                    nextBtn.disabled = currentPage >= totalPages;
                    nextBtn.addEventListener("click", () => {
                        if (currentPage < totalPages) {
                            currentPage++;
                            renderTablePage();
                        }
                    });
                    controlsWrap.appendChild(nextBtn);
                }

                paginationBar.hidden = false;
            }

            function applyFilter(queryText) {
                const normalized = (queryText || "").trim().toLowerCase();
                if (!normalized) {
                    filteredRows = allDataRows.slice();
                } else {
                    filteredRows = allDataRows.filter((row) =>
                        row.textContent.toLowerCase().includes(normalized)
                    );
                }
                currentPage = 1;
                renderTablePage();
            }

            if (searchInputEl) {
                searchInputEl.addEventListener("input", () => {
                    applyFilter(searchInputEl.value);
                });

                // Auto-apply ?q= deep-link from Global Search, Priority Queue, or Notifications
                if (urlSearchQuery && !deepLinkApplied) {
                    deepLinkApplied = true;
                    searchInputEl.value = urlSearchQuery;
                    applyFilter(urlSearchQuery);
                    tableContainer.scrollIntoView({ behavior: "smooth", block: "center" });
                    return;
                }
            }

            renderTablePage();
        }

        document.querySelectorAll("[data-filter-table]").forEach((searchInputEl) => {
            const targetTable = $(searchInputEl.dataset.filterTable);
            if (targetTable) {
                initSearchablePaginatedTable(targetTable, searchInputEl);
            }
        });

        // Also paginate any standalone tables explicitly opted in via data-page-size
        document.querySelectorAll("table[data-page-size]").forEach((table) => {
            initSearchablePaginatedTable(table, null);
        });

        // =====================================================================
        // 10. LEGACY PAYMENTS HOOKS (TRANSITIONING TO payments.js IN BATCH 5)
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
                    if (tenderedInput && due > 0) {
                        tenderedInput.value = due.toFixed(2);
                        tenderedInput.readOnly = true;
                    }
                } else {
                    referenceInput.disabled = false;
                    referenceInput.placeholder = "Select payment method first";
                    if (refHint) refHint.textContent = "GCash";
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

        // Digital E-Receipt modal controller (moving to payments.js in Batch 5)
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