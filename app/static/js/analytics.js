/* ==========================================================================
   MODULE: app/static/js/analytics.js
   DESCRIPTION: Offline-capable Chart.js Business Intelligence controller for
                the WashWise Owner Dashboard. Manages 4 interactive charts
                with clean empty/error states, instance lifecycle cleanup,
                request abort guards, and executive-formatted tooltips.
   ========================================================================== */

(() => {
    "use strict";

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const chartConfigs = {
            sales: { canvasId: "salesTrendChart", emptyId: "salesTrendEmpty" },
            services: { canvasId: "serviceBreakdownChart", emptyId: "serviceBreakdownEmpty" },
            payments: { canvasId: "paymentMethodsChart", emptyId: "paymentMethodsEmpty" },
            customers: { canvasId: "topCustomersChart", emptyId: "topCustomersEmpty" },
        };

        // Track active Chart.js instances for clean destruction and zero memory leaks
        const chartInstances = {
            sales: null,
            services: null,
            payments: null,
            customers: null,
        };

        let salesAbortController = null;

        const TEAL_PALETTE = [
            "#2a9d8f",
            "#3b82f6",
            "#10b981",
            "#f59e0b",
            "#6366f1",
            "#0ea5e9",
            "#14b8a6",
            "#64748b",
        ];

        const PAYMENT_PALETTE = [
            "#10b981",
            "#3b82f6",
            "#2a9d8f",
            "#f59e0b",
            "#6366f1",
        ];

        /**
         * Formats a numeric amount in Philippine Pesos with two decimal places.
         */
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

        /**
         * Formats axis tick values cleanly with thousand separators.
         */
        function formatPesoAxis(value) {
            const num = Number(value) || 0;
            return "₱" + num.toLocaleString("en-PH", { maximumFractionDigits: 0 });
        }

        /**
         * Formats an ISO YYYY-MM-DD date string safely without UTC day-shift issues.
         */
        function formatIsoDate(isoStr, includeYear = false) {
            if (!isoStr || typeof isoStr !== "string") return "";
            const parts = isoStr.split("-");
            if (parts.length !== 3) return isoStr;

            const year = parseInt(parts[0], 10);
            const month = parseInt(parts[1], 10) - 1;
            const day = parseInt(parts[2], 10);
            const dt = new Date(year, month, day);
            if (Number.isNaN(dt.getTime())) return isoStr;

            const opts = includeYear
                ? { month: "short", day: "numeric", year: "numeric" }
                : { month: "short", day: "numeric" };
            return dt.toLocaleDateString("en-PH", opts);
        }

        /**
         * Returns a singular or plural count label (e.g., "1 order" vs. "4 orders").
         */
        function pluralize(count, singular, plural) {
            const n = Number(count) || 0;
            return `${n.toLocaleString("en-PH")} ${n === 1 ? singular : plural}`;
        }

        /**
         * Cycles a color palette array to match any number of chart data segments.
         */
        function buildColors(count, sourcePalette) {
            return Array.from({ length: count }, (_, idx) => sourcePalette[idx % sourcePalette.length]);
        }

        /**
         * Safely destroys an existing Chart.js instance if one is registered.
         */
        function destroyChart(key) {
            if (chartInstances[key]) {
                chartInstances[key].destroy();
                chartInstances[key] = null;
            }
        }

        /**
         * Displays an empty or error message inside a chart stage and hides the canvas.
         */
        function showChartState(key, message, isError = false) {
            const cfg = chartConfigs[key];
            if (!cfg) return;

            destroyChart(key);
            const canvas = $(cfg.canvasId);
            const emptyEl = $(cfg.emptyId);

            if (canvas) canvas.hidden = true;
            if (emptyEl) {
                emptyEl.textContent = message;
                emptyEl.classList.toggle("is-error", Boolean(isError));
                emptyEl.hidden = false;
            }
        }

        /**
         * Reveals the chart canvas and clears any prior empty or error message.
         */
        function showChartCanvas(key) {
            const cfg = chartConfigs[key];
            if (!cfg) return null;

            const canvas = $(cfg.canvasId);
            const emptyEl = $(cfg.emptyId);

            if (emptyEl) {
                emptyEl.hidden = true;
                emptyEl.classList.remove("is-error");
            }
            if (canvas) canvas.hidden = false;
            return canvas;
        }

        /**
         * Fetches JSON analytics data using same-origin session credentials.
         */
        async function fetchAnalyticsJson(url, signal) {
            const response = await fetch(url, {
                method: "GET",
                headers: { Accept: "application/json" },
                credentials: "same-origin",
                signal,
            });
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            return response.json();
        }

        // Guard against missing local Chart.js bundle
        if (typeof Chart === "undefined") {
            Object.keys(chartConfigs).forEach((key) => {
                showChartState(key, "Chart library failed to load. Please refresh the page.", true);
            });
            return;
        }

        // =====================================================================
        // 1. SALES REVENUE TREND (LINE CHART)
        // =====================================================================
        async function renderSalesTrend(days = 30) {
            const canvasEl = $(chartConfigs.sales.canvasId);
            if (!canvasEl) return;

            if (salesAbortController) {
                salesAbortController.abort();
            }
            salesAbortController = new AbortController();

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/sales-trend?days=${encodeURIComponent(days)}`,
                    salesAbortController.signal
                );

                const rawDates = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const hasData = Boolean(data.has_data) && values.some((v) => v > 0);

                if (!hasData || rawDates.length === 0) {
                    showChartState("sales", `No paid sales recorded in the last ${days} days.`);
                    return;
                }

                const canvas = showChartCanvas("sales");
                if (!canvas) return;

                destroyChart("sales");
                const ctx = canvas.getContext("2d");
                const gradient = ctx.createLinearGradient(0, 0, 0, 290);
                gradient.addColorStop(0, "rgba(42, 157, 143, 0.42)");
                gradient.addColorStop(1, "rgba(42, 157, 143, 0.0)");

                const shortLabels = rawDates.map((iso) => formatIsoDate(iso, false));

                chartInstances.sales = new Chart(ctx, {
                    type: "line",
                    data: {
                        labels: shortLabels,
                        datasets: [
                            {
                                label: "Daily Revenue",
                                data: values,
                                borderColor: "#2a9d8f",
                                backgroundColor: gradient,
                                borderWidth: 3,
                                pointBackgroundColor: "#ffffff",
                                pointBorderColor: "#2a9d8f",
                                pointBorderWidth: 2,
                                pointRadius: days <= 14 ? 4 : 2.5,
                                pointHoverRadius: 6,
                                fill: true,
                                tension: 0.35,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        interaction: { mode: "index", intersect: false },
                        animation: { duration: 750, easing: "easeOutQuart" },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    title: (items) => {
                                        const idx = items[0]?.dataIndex ?? 0;
                                        return formatIsoDate(rawDates[idx], true);
                                    },
                                    label: (ctxItem) => " Revenue: " + formatPeso(ctxItem.parsed.y),
                                },
                            },
                        },
                        scales: {
                            y: {
                                beginAtZero: true,
                                grid: { color: "rgba(42, 157, 143, 0.1)" },
                                ticks: {
                                    color: "#4e6e6c",
                                    callback: (val) => formatPesoAxis(val),
                                },
                            },
                            x: {
                                grid: { display: false },
                                ticks: {
                                    color: "#4e6e6c",
                                    autoSkip: true,
                                    maxTicksLimit: days <= 7 ? 7 : 8,
                                    maxRotation: 0,
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Sales trend error:", err);
                showChartState("sales", "Unable to load sales revenue trend right now.", true);
            }
        }

        // =====================================================================
        // 2. SERVICE BREAKDOWN (DOUGHNUT CHART)
        // =====================================================================
        async function renderServiceBreakdown() {
            const canvasEl = $(chartConfigs.services.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson("/api/analytics/service-breakdown");
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || labels.length === 0 || totalRevenue <= 0) {
                    showChartState("services", "No service orders recorded yet.");
                    return;
                }

                const canvas = showChartCanvas("services");
                if (!canvas) return;

                destroyChart("services");
                chartInstances.services = new Chart(canvas.getContext("2d"), {
                    type: "doughnut",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: values,
                                backgroundColor: buildColors(values.length, TEAL_PALETTE),
                                borderColor: "#ffffff",
                                borderWidth: 2,
                                hoverOffset: 6,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: "62%",
                        animation: { animateScale: true, duration: 750 },
                        plugins: {
                            legend: {
                                position: "bottom",
                                labels: {
                                    color: "#102a2a",
                                    padding: 14,
                                    usePointStyle: true,
                                    font: { weight: "600", size: 12 },
                                },
                            },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const val = Number(ctxItem.parsed) || 0;
                                        const pct = totalRevenue > 0 ? ((val / totalRevenue) * 100).toFixed(1) : "0.0";
                                        const countStr = pluralize(counts[idx], "order", "orders");
                                        return ` ${ctxItem.label}: ${formatPeso(val)} (${pct}% • ${countStr})`;
                                    },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                console.error("[Analytics] Service breakdown error:", err);
                showChartState("services", "Unable to load service breakdown right now.", true);
            }
        }

        // =====================================================================
        // 3. PAYMENT METHOD DISTRIBUTION (PIE CHART)
        // =====================================================================
        async function renderPaymentMethods() {
            const canvasEl = $(chartConfigs.payments.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson("/api/analytics/payment-methods");
                const rawLabels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || rawLabels.length === 0 || totalRevenue <= 0) {
                    showChartState("payments", "No paid transactions recorded yet.");
                    return;
                }

                const labels = rawLabels.map((lbl) => String(lbl).replace(/_/g, " ").toUpperCase());
                const canvas = showChartCanvas("payments");
                if (!canvas) return;

                destroyChart("payments");
                chartInstances.payments = new Chart(canvas.getContext("2d"), {
                    type: "pie",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: values,
                                backgroundColor: buildColors(values.length, PAYMENT_PALETTE),
                                borderColor: "#ffffff",
                                borderWidth: 2,
                                hoverOffset: 6,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: { animateRotate: true, duration: 750 },
                        plugins: {
                            legend: {
                                position: "bottom",
                                labels: {
                                    color: "#102a2a",
                                    padding: 14,
                                    usePointStyle: true,
                                    font: { weight: "600", size: 12 },
                                },
                            },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const val = Number(ctxItem.parsed) || 0;
                                        const pct = totalRevenue > 0 ? ((val / totalRevenue) * 100).toFixed(1) : "0.0";
                                        const txnStr = pluralize(counts[idx], "payment", "payments");
                                        return ` ${ctxItem.label}: ${formatPeso(val)} (${pct}% • ${txnStr})`;
                                    },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                console.error("[Analytics] Payment methods error:", err);
                showChartState("payments", "Unable to load payment method distribution right now.", true);
            }
        }

        // =====================================================================
        // 4. TOP 5 CUSTOMERS BY SPENDING (HORIZONTAL BAR CHART)
        // =====================================================================
        async function renderTopCustomers() {
            const canvasEl = $(chartConfigs.customers.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson("/api/analytics/top-customers?limit=5");
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];

                if (!data.has_data || labels.length === 0) {
                    showChartState("customers", "No customer payment history recorded yet.");
                    return;
                }

                const canvas = showChartCanvas("customers");
                if (!canvas) return;

                destroyChart("customers");
                chartInstances.customers = new Chart(canvas.getContext("2d"), {
                    type: "bar",
                    data: {
                        labels,
                        datasets: [
                            {
                                label: "Total Spent",
                                data: values,
                                backgroundColor: "rgba(42, 157, 143, 0.84)",
                                hoverBackgroundColor: "#1b6b61",
                                borderColor: "#1b6b61",
                                borderWidth: 1.5,
                                borderRadius: 8,
                                maxBarThickness: 34,
                            },
                        ],
                    },
                    options: {
                        indexAxis: "y",
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: { duration: 750 },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const spent = formatPeso(ctxItem.parsed.x);
                                        const orderStr = pluralize(counts[idx], "order", "orders");
                                        return ` Total Spent: ${spent} (${orderStr})`;
                                    },
                                },
                            },
                        },
                        scales: {
                            x: {
                                beginAtZero: true,
                                grid: { color: "rgba(42, 157, 143, 0.1)" },
                                ticks: {
                                    color: "#4e6e6c",
                                    callback: (val) => formatPesoAxis(val),
                                },
                            },
                            y: {
                                grid: { display: false },
                                ticks: {
                                    color: "#102a2a",
                                    font: { weight: "600" },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                console.error("[Analytics] Top customers error:", err);
                showChartState("customers", "Unable to load top customers right now.", true);
            }
        }

        // Bind date-range selector and load all 4 Owner analytics charts concurrently
        const filterSelect = $("salesRangeFilter");
        if (filterSelect) {
            filterSelect.addEventListener("change", () => {
                const selectedDays = parseInt(filterSelect.value, 10) || 30;
                renderSalesTrend(selectedDays);
            });
        }

        const initialDays = filterSelect ? parseInt(filterSelect.value, 10) || 30 : 30;
        renderSalesTrend(initialDays);
        renderServiceBreakdown();
        renderPaymentMethods();
        renderTopCustomers();
    });
})();