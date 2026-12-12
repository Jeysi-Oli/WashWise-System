/*
SCRIPT: app/static/js/dashboard.js
DESCRIPTION: Power clickable Recent Orders rows and tab-visibility-aware live
             polling for Dashboard KPIs, Counter Focus queue, dynamic shop
             weather, and Workspace pill sync state without full page reloads.
*/

(() => {
    "use strict";

    const LIVE_ENDPOINT = "/api/dashboard/live";
    const POLL_INTERVAL_MS = 20000; // 20 seconds while tab is active

    // Static trusted inline SVG templates for weather tones & empty queue state
    const WEATHER_ICONS = {
        rain:
            '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M16 13a4 4 0 0 0-3.8-4 5 5 0 0 0-9.7 1.7A3.5 3.5 0 0 0 4 17h12a3.5 3.5 0 0 0 0-7z" />' +
            '<line x1="8" y1="20" x2="7" y2="22" />' +
            '<line x1="12" y1="20" x2="11" y2="22" />' +
            '<line x1="16" y1="20" x2="15" y2="22" />' +
            "</svg>",
        clear:
            '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<circle cx="12" cy="12" r="4" />' +
            '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />' +
            "</svg>",
        cloud:
            '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z" />' +
            "</svg>",
    };

    const EMPTY_QUEUE_ICON =
        '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
        '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />' +
        '<polyline points="22 4 12 14.01 9 11.01" />' +
        "</svg>";

    const ALLOWED_WEATHER_TONES = new Set(["rain", "humid", "clear", "neutral"]);

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        // Greeting & Workspace live-pulse pill
        const greetingPrefixEl = $("dashboardGreetingPrefix");
        const workspacePillEl = $("dashboardWorkspacePill");

        // Role-scoped KPI value elements
        const kpiEls = {
            todaySales: $("todaySalesCard"),
            assigned: $("assignedCount"),
            pending: $("pendingCount"),
            inProgress: $("inProgressCount"),
            completed: $("completedCount"),
        };

        // Recent Orders & Counter Focus containers
        const recentCountChipEl = $("recentOrdersCountChip");
        const recentBodyEl = $("recentOrdersBody");
        const counterActiveChipEl = $("counterActiveChip");
        const queueReadyEl = $("queueReadyCount");
        const queueUnpaidEl = $("queueUnpaidCount");
        const priorityListEl = $("priorityQueueList");

        // Weather advisory elements
        const weatherEls = {
            card: $("dashboardWeatherCard"),
            icon: $("dashboardWeatherIcon"),
            location: $("dashboardWeatherLocation"),
            condition: $("dashboardWeatherCondition"),
            tempPill: $("dashboardWeatherTempPill"),
            temp: $("dashboardWeatherTemp"),
            metrics: $("dashboardWeatherMetrics"),
            rain: $("dashboardWeatherRain"),
            humidity: $("dashboardWeatherHumidity"),
            updated: $("dashboardWeatherUpdated"),
            advisory: $("dashboardWeatherAdvisory"),
        };

        // Guard: run only on the Dashboard page
        if (!recentBodyEl && !priorityListEl) return;

        let pollTimerId = null;
        let activeController = null;
        let isPollingStopped = false;
        let lastRecentSignature = "";
        let lastPrioritySignature = "";
        let lastWeatherTone = "";

        // =====================================================================
        // FORMATTERS & SAFETY HELPERS
        // =====================================================================
        function formatPeso(value) {
            const num = Number(value) || 0;
            return (
                "₱" +
                num.toLocaleString("en-PH", {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                })
            );
        }

        function formatInteger(value) {
            return String(Math.max(0, Math.round(Number(value) || 0)));
        }

        function toStatusSlug(rawStatus) {
            return String(rawStatus || "")
                .trim()
                .toLowerCase()
                .replace(/[^a-z0-9]+/g, "-")
                .replace(/^-|-$/g, "");
        }

        function isSafeRelativeUrl(url) {
            return typeof url === "string" && url.startsWith("/") && !url.startsWith("//");
        }

        function updateTextWithFlash(el, nextText) {
            if (!el) return;
            const prevText = (el.textContent || "").trim();
            if (prevText === nextText) return;

            el.textContent = nextText;
            el.classList.remove("kpi-value-flash");
            // Force reflow so rapid consecutive changes still replay the subtle highlight
            void el.offsetWidth;
            el.classList.add("kpi-value-flash");
        }

        function setWorkspaceSyncState(state, tooltipText) {
            if (!workspacePillEl) return;
            workspacePillEl.classList.remove("is-syncing", "is-offline");
            if (state === "syncing") workspacePillEl.classList.add("is-syncing");
            if (state === "offline") workspacePillEl.classList.add("is-offline");
            if (tooltipText) {
                workspacePillEl.title = tooltipText;
            }
        }

        // =====================================================================
        // 1. CLICKABLE RECENT ORDERS ROW DELEGATION (MOUSE + KEYBOARD)
        // =====================================================================
        function navigateToRowTarget(row) {
            if (!row) return;
            const targetUrl = row.dataset.href || "";
            if (isSafeRelativeUrl(targetUrl)) {
                window.location.assign(targetUrl);
            }
        }

        if (recentBodyEl) {
            recentBodyEl.addEventListener("click", (event) => {
                const row = event.target.closest("tr.recent-order-row");
                if (!row) return;

                // Preserve native browser behavior if user clicked the inner <a> or used modifier keys
                if (
                    event.target.closest("a") ||
                    event.metaKey ||
                    event.ctrlKey ||
                    event.shiftKey ||
                    event.altKey
                ) {
                    return;
                }

                // Do not navigate if the user is highlighting text to copy an order number
                const selection = window.getSelection ? window.getSelection().toString() : "";
                if (selection && selection.trim().length > 0) return;

                navigateToRowTarget(row);
            });

            recentBodyEl.addEventListener("keydown", (event) => {
                if (event.key !== "Enter" && event.key !== " ") return;
                const row = event.target.closest("tr.recent-order-row");
                if (!row || event.target.closest("a")) return;

                event.preventDefault();
                navigateToRowTarget(row);
            });
        }

        // =====================================================================
        // 2. XSS-SAFE DOM RENDERERS FOR LIVE UPDATES
        // =====================================================================
        function renderRecentOrders(orders) {
            if (!recentBodyEl) return;

            const safeList = Array.isArray(orders) ? orders : [];
            if (recentCountChipEl) {
                recentCountChipEl.textContent = String(safeList.length);
            }

            const signature = JSON.stringify(safeList);
            if (signature === lastRecentSignature) return;
            lastRecentSignature = signature;

            const fragment = document.createDocumentFragment();

            if (safeList.length === 0) {
                const emptyTr = document.createElement("tr");
                const emptyTd = document.createElement("td");
                emptyTd.colSpan = 4;
                emptyTd.className = "table-empty";
                emptyTd.textContent = "No recent orders yet.";
                emptyTr.appendChild(emptyTd);
                fragment.appendChild(emptyTr);
            } else {
                safeList.forEach((order) => {
                    const orderUrl = isSafeRelativeUrl(order.url) ? order.url : "/orders";
                    const orderNum = String(order.order_number || "");
                    const customerName = String(order.customer_name || "Customer");
                    const serviceName = String(order.service_name || "—");
                    const rawStatus = String(order.status || "");

                    const tr = document.createElement("tr");
                    tr.className = "recent-order-row";
                    tr.dataset.href = orderUrl;
                    tr.tabIndex = 0;
                    tr.setAttribute("role", "link");
                    tr.setAttribute(
                        "aria-label",
                        `Open order ${orderNum} for ${customerName}`
                    );

                    // Col 1: Order & Customer (2-line stacked link)
                    const tdCustomer = document.createElement("td");
                    tdCustomer.className = "cell-order-customer";

                    const link = document.createElement("a");
                    link.href = orderUrl;
                    link.className = "recent-order-link";

                    const nameSpan = document.createElement("span");
                    nameSpan.className = "recent-customer-name";
                    nameSpan.textContent = customerName;

                    const codeSpan = document.createElement("span");
                    codeSpan.className = "recent-order-code";
                    codeSpan.textContent = orderNum;

                    link.appendChild(nameSpan);
                    link.appendChild(codeSpan);
                    tdCustomer.appendChild(link);

                    // Col 2: Service (with full hover title for long multi-service labels)
                    const tdService = document.createElement("td");
                    tdService.className = "cell-service";
                    tdService.title = serviceName !== "—" ? serviceName : "";
                    tdService.textContent = serviceName;

                    // Col 3: Total
                    const tdTotal = document.createElement("td");
                    tdTotal.className = "cell-money cell-money-right";
                    tdTotal.textContent = formatPeso(order.total_amount);

                    // Col 4: Status Pill (clean, no arrow clutter)
                    const tdStatus = document.createElement("td");
                    tdStatus.className = "cell-status-action";

                    const statusBadge = document.createElement("span");
                    const slug = toStatusSlug(rawStatus);
                    statusBadge.className = slug ? `status status-${slug}` : "status";
                    statusBadge.textContent = rawStatus.toUpperCase();

                    tdStatus.appendChild(statusBadge);

                    tr.appendChild(tdCustomer);
                    tr.appendChild(tdService);
                    tr.appendChild(tdTotal);
                    tr.appendChild(tdStatus);
                    fragment.appendChild(tr);
                });
            }

            recentBodyEl.replaceChildren(fragment);
        }

        function renderPriorityQueue(items, counts) {
            const safeItems = Array.isArray(items) ? items : [];
            const activeCount = counts ? Number(counts.active || 0) : safeItems.length;
            const readyCount = counts ? Number(counts.ready || 0) : 0;
            const unpaidCount = counts ? Number(counts.unpaid || 0) : 0;

            if (counterActiveChipEl) {
                counterActiveChipEl.textContent = `${activeCount} active`;
            }
            updateTextWithFlash(queueReadyEl, formatInteger(readyCount));
            updateTextWithFlash(queueUnpaidEl, formatInteger(unpaidCount));

            if (!priorityListEl) return;

            const signature = JSON.stringify(safeItems);
            if (signature === lastPrioritySignature) return;
            lastPrioritySignature = signature;

            const fragment = document.createDocumentFragment();

            if (safeItems.length === 0) {
                const emptyBox = document.createElement("div");
                emptyBox.className = "priority-queue-empty";

                const iconWrap = document.createElement("span");
                iconWrap.className = "priority-empty-icon";
                iconWrap.setAttribute("aria-hidden", "true");
                iconWrap.innerHTML = EMPTY_QUEUE_ICON;

                const titleEl = document.createElement("strong");
                titleEl.textContent = "All caught up!";

                const descEl = document.createElement("span");
                descEl.textContent = "No pending pickups or unpaid orders in the queue.";

                emptyBox.appendChild(iconWrap);
                emptyBox.appendChild(titleEl);
                emptyBox.appendChild(descEl);
                fragment.appendChild(emptyBox);
            } else {
                safeItems.forEach((item) => {
                    const isReady = item.status === "ready";
                    const isPaid = Boolean(item.is_paid);
                    const targetUrl = isSafeRelativeUrl(item.url) ? item.url : "/orders";

                    const card = document.createElement("a");
                    card.href = targetUrl;
                    card.className = `priority-queue-item ${isReady ? "is-ready" : "is-unpaid"}`;

                    // Row 1: Customer Name + Peso Amount
                    const topRow = document.createElement("div");
                    topRow.className = "priority-item-top";

                    const custSpan = document.createElement("span");
                    custSpan.className = "priority-item-customer";
                    custSpan.textContent = String(item.customer_name || "Customer");

                    const amountSpan = document.createElement("span");
                    amountSpan.className = "priority-item-amount";
                    amountSpan.textContent = formatPeso(item.total_amount);

                    topRow.appendChild(custSpan);
                    topRow.appendChild(amountSpan);

                    // Row 2: Order ID + Status Tags + Micro Action Pill
                    const bottomRow = document.createElement("div");
                    bottomRow.className = "priority-item-bottom";

                    const metaGroup = document.createElement("div");
                    metaGroup.className = "priority-item-meta";

                    const idSpan = document.createElement("span");
                    idSpan.className = "priority-item-id";
                    idSpan.textContent = String(item.order_number || "");

                    const tagsWrap = document.createElement("div");
                    tagsWrap.className = "priority-item-tags";

                    if (isReady) {
                        const readyTag = document.createElement("span");
                        readyTag.className = "status status-ready";
                        readyTag.textContent = "Ready";
                        tagsWrap.appendChild(readyTag);
                    }

                    const payTag = document.createElement("span");
                    payTag.className = isPaid ? "status status-completed" : "status status-pending";
                    payTag.textContent = isPaid ? "Paid" : "Unpaid";
                    tagsWrap.appendChild(payTag);

                    metaGroup.appendChild(idSpan);
                    metaGroup.appendChild(tagsWrap);

                    const ctaSpan = document.createElement("span");
                    ctaSpan.className = `priority-item-cta ${isPaid ? "is-release" : "is-collect"}`;
                    ctaSpan.textContent = isPaid ? "Release →" : "Collect →";

                    bottomRow.appendChild(metaGroup);
                    bottomRow.appendChild(ctaSpan);

                    card.appendChild(topRow);
                    card.appendChild(bottomRow);
                    fragment.appendChild(card);
                });
            }

            priorityListEl.replaceChildren(fragment);
        }

        function renderWeather(weather) {
            if (!weather || !weatherEls.card) return;

            const tone = ALLOWED_WEATHER_TONES.has(weather.advisory_tone)
                ? weather.advisory_tone
                : "neutral";

            if (tone !== lastWeatherTone) {
                weatherEls.card.className = `weather-advisory-card tone-${tone}`;
                if (weatherEls.icon) {
                    if (tone === "rain") {
                        weatherEls.icon.innerHTML = WEATHER_ICONS.rain;
                    } else if (tone === "clear") {
                        weatherEls.icon.innerHTML = WEATHER_ICONS.clear;
                    } else {
                        weatherEls.icon.innerHTML = WEATHER_ICONS.cloud;
                    }
                }
                lastWeatherTone = tone;
            }

            if (weatherEls.location && weather.location) {
                weatherEls.location.textContent = String(weather.location);
            }

            const isAvailable = Boolean(weather.available);

            if (weatherEls.condition) {
                weatherEls.condition.textContent = isAvailable
                    ? `${weather.condition || "Cloudy"}${weather.is_cached ? " • Cached" : ""}`
                    : "Offline Mode";
            }

            if (weatherEls.tempPill && weatherEls.temp) {
                const hasTemp =
                    isAvailable && weather.temp_c !== null && weather.temp_c !== undefined;
                weatherEls.tempPill.hidden = !hasTemp;
                if (hasTemp) {
                    weatherEls.temp.textContent = `${Number(weather.temp_c).toFixed(1)}°C`;
                }
            }

            if (weatherEls.metrics) {
                weatherEls.metrics.hidden = !isAvailable;
                if (isAvailable) {
                    if (weatherEls.rain) {
                        weatherEls.rain.textContent = `${Math.round(Number(weather.rain_prob) || 0)}%`;
                    }
                    if (weatherEls.humidity) {
                        weatherEls.humidity.textContent = `${Math.round(Number(weather.humidity) || 0)}%`;
                    }
                    if (weatherEls.updated) {
                        const updatedStr = String(weather.updated_at || "").trim();
                        weatherEls.updated.hidden = !updatedStr;
                        weatherEls.updated.textContent = updatedStr;
                    }
                }
            }

            if (weatherEls.advisory && weather.advisory) {
                weatherEls.advisory.textContent = String(weather.advisory);
            }
        }

        function applyDashboardSnapshot(payload) {
            if (!payload || !payload.ok) return;

            if (greetingPrefixEl && payload.greeting) {
                greetingPrefixEl.textContent = String(payload.greeting);
            }

            const kpis = payload.kpis || {};
            if (kpiEls.todaySales && kpis.today_sales !== undefined) {
                updateTextWithFlash(kpiEls.todaySales, formatPeso(kpis.today_sales));
            }
            if (kpiEls.assigned && kpis.assigned_count !== undefined) {
                updateTextWithFlash(kpiEls.assigned, formatInteger(kpis.assigned_count));
            }
            if (kpiEls.pending && kpis.pending_count !== undefined) {
                updateTextWithFlash(kpiEls.pending, formatInteger(kpis.pending_count));
            }
            if (kpiEls.inProgress && kpis.in_progress_count !== undefined) {
                updateTextWithFlash(kpiEls.inProgress, formatInteger(kpis.in_progress_count));
            }
            if (kpiEls.completed && kpis.completed_count !== undefined) {
                updateTextWithFlash(kpiEls.completed, formatInteger(kpis.completed_count));
            }

            renderRecentOrders(payload.recent_orders);
            renderPriorityQueue(payload.priority_orders, payload.queue_counts);
            renderWeather(payload.weather);

            const tooltip = payload.synced_at
                ? `Live auto-sync active • Last updated ${payload.synced_at}`
                : "Live auto-sync active";
            setWorkspaceSyncState("live", tooltip);
        }

        // =====================================================================
        // 3. TAB-VISIBILITY-AWARE LIVE POLLING ENGINE
        // =====================================================================
        function clearPollTimer() {
            if (pollTimerId !== null) {
                window.clearTimeout(pollTimerId);
                pollTimerId = null;
            }
        }

        function scheduleNextPoll() {
            clearPollTimer();
            if (isPollingStopped || document.hidden) return;
            pollTimerId = window.setTimeout(syncDashboardLive, POLL_INTERVAL_MS);
        }

        async function syncDashboardLive() {
            if (isPollingStopped || document.hidden) return;

            if (activeController) {
                activeController.abort();
            }
            const controller = new AbortController();
            activeController = controller;

            setWorkspaceSyncState("syncing", "Syncing live dashboard data...");

            try {
                const response = await fetch(LIVE_ENDPOINT, {
                    method: "GET",
                    headers: { Accept: "application/json" },
                    credentials: "same-origin",
                    cache: "no-store",
                    signal: controller.signal,
                });

                // Stop polling cleanly if the user's session expired and Flask redirected to /login
                const contentType = response.headers.get("content-type") || "";
                if (
                    response.status === 401 ||
                    response.status === 403 ||
                    response.redirected ||
                    !contentType.includes("application/json")
                ) {
                    isPollingStopped = true;
                    setWorkspaceSyncState("offline", "Live sync paused — please sign in again");
                    return;
                }

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }

                const payload = await response.json();
                if (activeController === controller) {
                    applyDashboardSnapshot(payload);
                }
            } catch (err) {
                if (err.name === "AbortError") return;
                console.warn("[Dashboard Live] Sync retry scheduled:", err);
                setWorkspaceSyncState("offline", "Connection interrupted — retrying automatically");
            } finally {
                if (activeController === controller) {
                    activeController = null;
                    scheduleNextPoll();
                }
            }
        }

        // Pause polling in background tabs and refresh immediately upon returning
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) {
                clearPollTimer();
                if (activeController) {
                    activeController.abort();
                    activeController = null;
                }
            } else if (!isPollingStopped) {
                syncDashboardLive();
            }
        });

        window.addEventListener("online", () => {
            if (!isPollingStopped && !document.hidden) {
                syncDashboardLive();
            }
        });

        window.addEventListener("offline", () => {
            clearPollTimer();
            setWorkspaceSyncState("offline", "Offline — waiting for internet connection");
        });

        // Kick off first background poll after initial server-rendered snapshot settles
        scheduleNextPoll();
    });
})();