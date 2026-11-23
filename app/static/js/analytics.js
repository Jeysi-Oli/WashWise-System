/* ==========================================================================
   MODULE: app/static/js/analytics.js
   DESCRIPTION: Offline-capable Business Intelligence controller for the
                dedicated Owner Analytics page (/analytics). Synchronizes
                period KPI cards and all 5 Chart.js visualizations under a
                single global date-range filter with refresh controls,
                AbortController race protection, smooth in-place updates,
                and AI Sales Forecasting with Weather context.
   ========================================================================== */

(() => {
    "use strict";

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const rangeFilter = $("analyticsRangeFilter");
        const refreshBtn = $("analyticsRefreshBtn");
        const lastUpdatedEl = $("analyticsLastUpdated");
        const salesRangeChip = $("salesRangeChip");

        // Period-scoped executive KPI card elements
        const kpiEls = {
            revenue: $("kpiPeriodRevenue"),
            revenueSub: $("kpiPeriodRevSub"),
            orders: $("kpiPeriodOrders"),
            paidSub: $("kpiPaidTxnSub"),
            aov: $("kpiAvgOrderValue"),
            topService: $("kpiTopService"),
        };

        const chartConfigs = {
            forecast: { canvasId: "salesForecastChart", emptyId: "salesForecastEmpty" },
            sales: { canvasId: "salesTrendChart", emptyId: "salesTrendEmpty" },
            services: { canvasId: "serviceBreakdownChart", emptyId: "serviceBreakdownEmpty" },
            payments: { canvasId: "paymentMethodsChart", emptyId: "paymentMethodsEmpty" },
            customers: { canvasId: "topCustomersChart", emptyId: "topCustomersEmpty" },
        };

        // Active Chart.js instances tracked for smooth in-place updates and cleanup
        const chartInstances = {
            forecast: null,
            sales: null,
            services: null,
            payments: null,
            customers: null,
        };

        // Mutable metadata store so tooltip callbacks always read fresh period values
        const chartMeta = {
            forecast: { weatherContext: [] },
            sales: { rawDates: [] },
            services: { counts: [], total: 0 },
            payments: { counts: [], total: 0 },
            customers: { counts: [] },
        };

        let activeController = null;

        const PERIOD_LABELS = {
            "7": "Last 7 Days",
            "30": "Last 30 Days",
            "90": "Last 90 Days",
            all: "All Time",
        };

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
         * Returns the human-readable label for a global period key.
         */
        function getPeriodLabel(period) {
            return PERIOD_LABELS[String(period)] || `Last ${period} Days`;
        }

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
         * Safely destroys a registered Chart.js instance.
         */
        function destroyChart(key) {
            if (chartInstances[key]) {
                chartInstances[key].destroy();
                chartInstances[key] = null;
            }
        }

        /**
         * Shows an empty or error state inside a chart stage and hides its canvas.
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
         * Reveals the chart canvas and hides any prior empty or error message.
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

        /**
         * Triggers a smooth Chart.js update (optionally replaying entry animation on refresh).
         */
        function applySmoothUpdate(chart, replayAnimation) {
            if (!chart) return;
            if (replayAnimation) {
                chart.reset();
            }
            chart.update();
        }

        // Guard against missing local Chart.js bundle
        if (typeof Chart === "undefined") {
            Object.keys(chartConfigs).forEach((key) => {
                showChartState(key, "Chart library failed to load. Please refresh the page.", true);
            });
            if (lastUpdatedEl) {
                lastUpdatedEl.textContent = "Chart library unavailable.";
            }
            return;
        }

        // =====================================================================
        // 1. PERIOD KPI SUMMARY CARDS
        // =====================================================================
        async function updateSummaryKpis(period, signal) {
            const periodLabel = getPeriodLabel(period);
            const data = await fetchAnalyticsJson(
                `/api/analytics/summary?days=${encodeURIComponent(period)}`,
                signal
            );

            if (kpiEls.revenue) {
                kpiEls.revenue.textContent = formatPeso(data.period_revenue);
            }
            if (kpiEls.revenueSub) {
                kpiEls.revenueSub.textContent = `Paid revenue (${periodLabel})`;
            }
            if (kpiEls.orders) {
                kpiEls.orders.textContent = (Number(data.period_orders) || 0).toLocaleString("en-PH");
            }
            if (kpiEls.paidSub) {
                kpiEls.paidSub.textContent = `${pluralize(data.paid_transactions, "paid transaction", "paid transactions")}`;
            }
            if (kpiEls.aov) {
                kpiEls.aov.textContent = formatPeso(data.avg_order_value);
            }
            if (kpiEls.topService) {
                kpiEls.topService.textContent = data.top_service || "No data yet";
            }
        }

        // =====================================================================
        // 2. AI SALES FORECAST (LINE CHART WITH DASHED LINE & WEATHER CONTEXT)
        // =====================================================================
        async function renderSalesForecast(signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.forecast.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/forecast`,
                    signal
                );

                const rawDates = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const weatherContext = Array.isArray(data.weather_context) ? data.weather_context : [];

                if (!data.has_data || rawDates.length === 0) {
                    showChartState("forecast", "Forecasting model data not available.");
                    return;
                }

                const canvas = showChartCanvas("forecast");
                if (!canvas) return;

                chartMeta.forecast.weatherContext = weatherContext;
                const shortLabels = rawDates.map((iso) => formatIsoDate(iso, false));

                if (chartInstances.forecast) {
                    const existing = chartInstances.forecast;
                    existing.data.labels = shortLabels;
                    existing.data.datasets[0].data = values;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                const ctx = canvas.getContext("2d");
                const gradient = ctx.createLinearGradient(0, 0, 0, 290);
                gradient.addColorStop(0, "rgba(59, 130, 246, 0.42)");
                gradient.addColorStop(1, "rgba(59, 130, 246, 0.0)");

                chartInstances.forecast = new Chart(ctx, {
                    type: "line",
                    data: {
                        labels: shortLabels,
                        datasets: [
                            {
                                label: "Predicted Sales",
                                data: values,
                                borderColor: "#3b82f6", // Blue line to differentiate from actual teal line
                                backgroundColor: gradient,
                                borderWidth: 3,
                                borderDash: [6, 6], // Dashed line for forecast
                                pointBackgroundColor: "#ffffff",
                                pointBorderColor: "#3b82f6",
                                pointBorderWidth: 2,
                                pointRadius: 4,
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
                        animation: { duration: 700, easing: "easeOutQuart" },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    title: (items) => {
                                        const idx = items[0]?.dataIndex ?? 0;
                                        return formatIsoDate(chartMeta.forecast.rawDates ? chartMeta.forecast.rawDates[idx] : rawDates[idx], true) + " (Forecast)";
                                    },
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const weatherCode = chartMeta.forecast.weatherContext[idx];
                                        const weatherText = weatherCode === 1 ? "🌧️ Rainy" : "☀️ Sunny";
                                        return ` Predicted: ${formatPeso(ctxItem.parsed.y)} (${weatherText})`;
                                    },
                                },
                            },
                        },
                        scales: {
                            y: {
                                beginAtZero: true,
                                grid: { color: "rgba(59, 130, 246, 0.1)" },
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
                                    maxTicksLimit: 7,
                                    maxRotation: 0,
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Sales forecast error:", err);
                showChartState("forecast", "Unable to load AI forecast right now.", true);
            }
        }

        // =====================================================================
        // 3. SALES REVENUE TREND (LINE CHART)
        // =====================================================================
        async function renderSalesTrend(period, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.sales.canvasId);
            if (!canvasEl) return;

            const periodLabel = getPeriodLabel(period);
            if (salesRangeChip) {
                salesRangeChip.textContent = periodLabel;
            }

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/sales-trend?days=${encodeURIComponent(period)}`,
                    signal
                );

                const rawDates = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const hasData = Boolean(data.has_data) && values.some((v) => v > 0);

                if (!hasData || rawDates.length === 0) {
                    const emptyText =
                        period === "all"
                            ? "No paid sales recorded yet."
                            : `No paid sales recorded in the ${periodLabel.toLowerCase()}.`;
                    showChartState("sales", emptyText);
                    return;
                }

                const canvas = showChartCanvas("sales");
                if (!canvas) return;

                chartMeta.sales.rawDates = rawDates;
                const shortLabels = rawDates.map((iso) => formatIsoDate(iso, false));
                const isCompactRange = rawDates.length <= 14;
                const pointRadius = isCompactRange ? 4 : 2.5;
                const maxTicksLimit = isCompactRange ? 7 : 8;

                if (chartInstances.sales) {
                    const existing = chartInstances.sales;
                    existing.data.labels = shortLabels;
                    existing.data.datasets[0].data = values;
                    existing.data.datasets[0].pointRadius = pointRadius;
                    existing.options.scales.x.ticks.maxTicksLimit = maxTicksLimit;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                const ctx = canvas.getContext("2d");
                const gradient = ctx.createLinearGradient(0, 0, 0, 290);
                gradient.addColorStop(0, "rgba(42, 157, 143, 0.42)");
                gradient.addColorStop(1, "rgba(42, 157, 143, 0.0)");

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
                                pointRadius,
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
                        animation: { duration: 700, easing: "easeOutQuart" },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                backgroundColor: "#102a2a",
                                padding: 11,
                                cornerRadius: 10,
                                callbacks: {
                                    title: (items) => {
                                        const idx = items[0]?.dataIndex ?? 0;
                                        return formatIsoDate(chartMeta.sales.rawDates[idx], true);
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
                                    maxTicksLimit,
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
        // 4. SERVICE BREAKDOWN (DOUGHNUT CHART)
        // =====================================================================
        async function renderServiceBreakdown(period, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.services.canvasId);
            if (!canvasEl) return;

            const periodLabel = getPeriodLabel(period);

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/service-breakdown?days=${encodeURIComponent(period)}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || labels.length === 0 || totalRevenue <= 0) {
                    const emptyText =
                        period === "all"
                            ? "No service orders recorded yet."
                            : `No service orders recorded in the ${periodLabel.toLowerCase()}.`;
                    showChartState("services", emptyText);
                    return;
                }

                const canvas = showChartCanvas("services");
                if (!canvas) return;

                chartMeta.services.counts = counts;
                chartMeta.services.total = totalRevenue;
                const colors = buildColors(values.length, TEAL_PALETTE);

                if (chartInstances.services) {
                    const existing = chartInstances.services;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = values;
                    existing.data.datasets[0].backgroundColor = colors;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.services = new Chart(canvas.getContext("2d"), {
                    type: "doughnut",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: values,
                                backgroundColor: colors,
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
                        animation: { animateScale: true, duration: 700, easing: "easeOutQuart" },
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
                                        const total = chartMeta.services.total;
                                        const pct = total > 0 ? ((val / total) * 100).toFixed(1) : "0.0";
                                        const countStr = pluralize(chartMeta.services.counts[idx], "order", "orders");
                                        return ` ${ctxItem.label}: ${formatPeso(val)} (${pct}% • ${countStr})`;
                                    },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Service breakdown error:", err);
                showChartState("services", "Unable to load service breakdown right now.", true);
            }
        }

        // =====================================================================
        // 5. PAYMENT METHOD DISTRIBUTION (PIE CHART)
        // =====================================================================
        async function renderPaymentMethods(period, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.payments.canvasId);
            if (!canvasEl) return;

            const periodLabel = getPeriodLabel(period);

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/payment-methods?days=${encodeURIComponent(period)}`,
                    signal
                );
                const rawLabels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || rawLabels.length === 0 || totalRevenue <= 0) {
                    const emptyText =
                        period === "all"
                            ? "No paid transactions recorded yet."
                            : `No paid transactions recorded in the ${periodLabel.toLowerCase()}.`;
                    showChartState("payments", emptyText);
                    return;
                }

                const labels = rawLabels.map((lbl) => String(lbl).replace(/_/g, " ").toUpperCase());
                const canvas = showChartCanvas("payments");
                if (!canvas) return;

                chartMeta.payments.counts = counts;
                chartMeta.payments.total = totalRevenue;
                const colors = buildColors(values.length, PAYMENT_PALETTE);

                if (chartInstances.payments) {
                    const existing = chartInstances.payments;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = values;
                    existing.data.datasets[0].backgroundColor = colors;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.payments = new Chart(canvas.getContext("2d"), {
                    type: "pie",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: values,
                                backgroundColor: colors,
                                borderColor: "#ffffff",
                                borderWidth: 2,
                                hoverOffset: 6,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: { animateRotate: true, duration: 700, easing: "easeOutQuart" },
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
                                        const total = chartMeta.payments.total;
                                        const pct = total > 0 ? ((val / total) * 100).toFixed(1) : "0.0";
                                        const txnStr = pluralize(chartMeta.payments.counts[idx], "payment", "payments");
                                        return ` ${ctxItem.label}: ${formatPeso(val)} (${pct}% • ${txnStr})`;
                                    },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Payment methods error:", err);
                showChartState("payments", "Unable to load payment method distribution right now.", true);
            }
        }

        // =====================================================================
        // 6. TOP 5 CUSTOMERS BY SPENDING (HORIZONTAL BAR CHART)
        // =====================================================================
        async function renderTopCustomers(period, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.customers.canvasId);
            if (!canvasEl) return;

            const periodLabel = getPeriodLabel(period);

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/top-customers?days=${encodeURIComponent(period)}&limit=5`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];

                if (!data.has_data || labels.length === 0) {
                    const emptyText =
                        period === "all"
                            ? "No customer payment history recorded yet."
                            : `No paid customer orders recorded in the ${periodLabel.toLowerCase()}.`;
                    showChartState("customers", emptyText);
                    return;
                }

                const canvas = showChartCanvas("customers");
                if (!canvas) return;

                chartMeta.customers.counts = counts;

                if (chartInstances.customers) {
                    const existing = chartInstances.customers;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = values;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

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
                        animation: { duration: 700, easing: "easeOutQuart" },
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
                                        const orderStr = pluralize(chartMeta.customers.counts[idx], "order", "orders");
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
                if (err.name === "AbortError") return;
                console.error("[Analytics] Top customers error:", err);
                showChartState("customers", "Unable to load top customers right now.", true);
            }
        }

        // =====================================================================
        // 7. GLOBAL ORCHESTRATOR (FILTER + REFRESH BUTTON)
        // =====================================================================
        function setRefreshingState(isRefreshing) {
            if (!refreshBtn) return;
            refreshBtn.disabled = isRefreshing;
            refreshBtn.classList.toggle("is-refreshing", isRefreshing);
        }

        async function loadAllAnalytics(period, replayAnimation = false) {
            if (activeController) {
                activeController.abort();
            }
            const controller = new AbortController();
            activeController = controller;

            setRefreshingState(true);
            if (lastUpdatedEl) {
                lastUpdatedEl.textContent = `Syncing ${getPeriodLabel(period)} analytics...`;
            }

            try {
                await Promise.allSettled([
                    updateSummaryKpis(period, controller.signal),
                    renderSalesForecast(controller.signal, replayAnimation), // Forecast ignores period (always 7 days)
                    renderSalesTrend(period, controller.signal, replayAnimation),
                    renderServiceBreakdown(period, controller.signal, replayAnimation),
                    renderPaymentMethods(period, controller.signal, replayAnimation),
                    renderTopCustomers(period, controller.signal, replayAnimation),
                ]);

                if (activeController === controller && lastUpdatedEl) {
                    const nowStr = new Date().toLocaleTimeString("en-PH", {
                        hour: "numeric",
                        minute: "2-digit",
                        second: "2-digit",
                        hour12: true,
                    });
                    lastUpdatedEl.textContent = `Showing ${getPeriodLabel(period)} • Last updated ${nowStr}`;
                }
            } finally {
                if (activeController === controller) {
                    setRefreshingState(false);
                }
            }
        }

        if (rangeFilter) {
            rangeFilter.addEventListener("change", () => {
                loadAllAnalytics(rangeFilter.value || "30", false);
            });
        }

        if (refreshBtn) {
            refreshBtn.addEventListener("click", () => {
                const currentPeriod = rangeFilter ? rangeFilter.value || "30" : "30";
                loadAllAnalytics(currentPeriod, true);
            });
        }

        const initialPeriod = rangeFilter ? rangeFilter.value || "30" : "30";
        loadAllAnalytics(initialPeriod, false);
    });
})();