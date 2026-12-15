/*
SCRIPT: app/static/js/analytics.js
DESCRIPTION: Orchestrate Owner Business Intelligence KPIs, floating custom date
             filtering, AI sales & demand forecasting, and glassmorphic
             storytelling Chart.js visuals.
*/

(() => {
    "use strict";

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        // Global toolbar & floating custom date popover controls
        const rangeFilter = $("analyticsRangeFilter");
        const refreshBtn = $("analyticsRefreshBtn");
        const lastUpdatedEl = $("analyticsLastUpdated");
        const activeRangeBtn = $("analyticsActiveRangeBtn");
        const activeRangeLabel = $("analyticsActiveRangeLabel");
        const customRangePopover = $("analyticsCustomRangePopover");
        const closeRangeBtn = $("analyticsCloseRangeBtn");
        const cancelRangeBtn = $("analyticsCancelRangeBtn");
        const applyRangeBtn = $("analyticsApplyRangeBtn");
        const startDateInput = $("analyticsStartDate");
        const endDateInput = $("analyticsEndDate");
        const rangeErrorEl = $("analyticsRangeError");

        // Chart badge chips
        const salesRangeChip = $("salesRangeChip");
        const peakDaysChip = $("peakDaysChip");
        const peakHoursChip = $("peakHoursChip");
        const customerRetentionChip = $("customerRetentionChip");

        // Forecast metric toggle buttons
        const fcToggleRevenue = $("fcToggleRevenue");
        const fcToggleOrders = $("fcToggleOrders");

        // Period-scoped executive KPI card elements
        const kpiEls = {
            revenue: $("kpiPeriodRevenue"),
            revenueSub: $("kpiPeriodRevSub"),
            orders: $("kpiPeriodOrders"),
            paidSub: $("kpiPaidTxnSub"),
            aov: $("kpiAvgOrderValue"),
            topService: $("kpiTopService"),
        };

        // Storytelling headline elements paired with each BI chart
        const storyEls = {
            sales: $("salesTrendStory"),
            services: $("serviceBreakdownStory"),
            peakDays: $("peakDaysStory"),
            peakHours: $("peakHoursStory"),
            payments: $("paymentMethodsStory"),
            retention: $("customerRetentionStory"),
            customers: $("topCustomersStory"),
        };

        const chartConfigs = {
            forecast: { canvasId: "salesForecastChart", emptyId: "salesForecastEmpty" },
            sales: { canvasId: "salesTrendChart", emptyId: "salesTrendEmpty" },
            services: { canvasId: "serviceBreakdownChart", emptyId: "serviceBreakdownEmpty" },
            peakDays: { canvasId: "peakDaysChart", emptyId: "peakDaysEmpty" },
            peakHours: { canvasId: "peakHoursChart", emptyId: "peakHoursEmpty" },
            payments: { canvasId: "paymentMethodsChart", emptyId: "paymentMethodsEmpty" },
            retention: { canvasId: "customerRetentionChart", emptyId: "customerRetentionEmpty" },
            customers: { canvasId: "topCustomersChart", emptyId: "topCustomersEmpty" },
        };

        // Active Chart.js instances tracked for smooth in-place updates and cleanup
        const chartInstances = {
            forecast: null,
            sales: null,
            services: null,
            peakDays: null,
            peakHours: null,
            payments: null,
            retention: null,
            customers: null,
        };

        // Mutable metadata store so toggle switches, gradients & tooltips stay dynamic
        const chartMeta = {
            forecast: {
                activeMetric: "revenue", // "revenue" | "orders"
                shortLabels: [],
                forecasts: [],
                revValues: [],
                revMae: 0,
                ordValues: [],
                ordMae: 0,
            },
            sales: { rawDates: [], avgDaily: 0 },
            services: { counts: [], total: 0 },
            peakDays: { fullLabels: [], counts: [], avgRevenues: [], totalRev: 0, peakIndex: -1 },
            peakHours: { revenues: [], totalOrders: 0, peakIndex: -1 },
            payments: { counts: [], total: 0 },
            retention: { revenues: [], customers: [], totalOrders: 0 },
            customers: { counts: [] },
        };

        // Unified active date filter state shared across all period-scoped endpoints
        const filterState = {
            mode: "preset", // "preset" | "custom"
            period: rangeFilter ? rangeFilter.value || "30" : "30",
            start: "",
            end: "",
        };

        let activeController = null;

        const PERIOD_LABELS = {
            "7": "Last 7 Days",
            "30": "Last 30 Days",
            "90": "Last 90 Days",
            all: "All Time",
        };

        // Translucent glass-harmonized palettes with crisp borders
        const TEAL_PALETTE = [
            "rgba(42, 157, 143, 0.88)",
            "rgba(59, 130, 246, 0.86)",
            "rgba(16, 185, 129, 0.86)",
            "rgba(245, 158, 11, 0.86)",
            "rgba(99, 102, 241, 0.86)",
            "rgba(14, 165, 233, 0.86)",
            "rgba(20, 184, 166, 0.86)",
            "rgba(100, 116, 139, 0.84)",
        ];

        const PAYMENT_PALETTE = [
            "rgba(16, 185, 129, 0.88)",
            "rgba(59, 130, 246, 0.88)",
            "rgba(42, 157, 143, 0.88)",
            "rgba(245, 158, 11, 0.88)",
            "rgba(99, 102, 241, 0.88)",
        ];

        const RETENTION_PALETTE = [
            "rgba(42, 157, 143, 0.9)",
            "rgba(59, 130, 246, 0.86)",
        ];

        // Unified frosted deep-teal glass tooltip styling across all Chart.js visuals
        const GLASS_TOOLTIP_BASE = {
            backgroundColor: "rgba(16, 42, 42, 0.9)",
            borderColor: "rgba(255, 255, 255, 0.24)",
            borderWidth: 1,
            titleColor: "#f8fafc",
            bodyColor: "#e2f5f2",
            padding: 12,
            cornerRadius: 12,
            displayColors: true,
        };

        // =====================================================================
        // SHARED FORMATTERS, GRADIENT BUILDERS & DOM HELPERS
        // =====================================================================
        function toLocalIsoDate(dt) {
            const year = dt.getFullYear();
            const month = String(dt.getMonth() + 1).padStart(2, "0");
            const day = String(dt.getDate()).padStart(2, "0");
            return `${year}-${month}-${day}`;
        }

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

        function formatPesoAxis(value) {
            const num = Number(value) || 0;
            return "₱" + num.toLocaleString("en-PH", { maximumFractionDigits: 0 });
        }

        function pluralize(count, singular, plural) {
            const n = Number(count) || 0;
            return `${n.toLocaleString("en-PH")} ${n === 1 ? singular : plural}`;
        }

        function buildColors(count, sourcePalette) {
            return Array.from({ length: count }, (_, idx) => sourcePalette[idx % sourcePalette.length]);
        }

        function makeVerticalGradient(chart, topColor, bottomColor, fallbackColor) {
            const { ctx, chartArea } = chart;
            if (!chartArea) return fallbackColor;
            const grad = ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
            grad.addColorStop(0, topColor);
            grad.addColorStop(1, bottomColor);
            return grad;
        }

        function makeHorizontalGradient(chart, leftColor, rightColor, fallbackColor) {
            const { ctx, chartArea } = chart;
            if (!chartArea) return fallbackColor;
            const grad = ctx.createLinearGradient(chartArea.left, 0, chartArea.right, 0);
            grad.addColorStop(0, leftColor);
            grad.addColorStop(1, rightColor);
            return grad;
        }

        function getFilterDisplayLabel(state) {
            if (state.mode === "custom" && state.start && state.end) {
                if (state.start === state.end) {
                    return formatIsoDate(state.start, true);
                }
                return `${formatIsoDate(state.start, false)} – ${formatIsoDate(state.end, true)}`;
            }
            return PERIOD_LABELS[String(state.period)] || `Last ${state.period} Days`;
        }

        function getEmptyWindowPhrase(state) {
            if (state.mode === "custom") {
                return `in ${getFilterDisplayLabel(state)}`;
            }
            if (state.period === "all") {
                return "yet";
            }
            return `in the ${getFilterDisplayLabel(state).toLowerCase()}`;
        }

        function buildFilterQuery(state, extraParams = {}) {
            const params = new URLSearchParams();
            if (state.mode === "custom" && state.start && state.end) {
                params.set("start", state.start);
                params.set("end", state.end);
            } else {
                params.set("days", state.period || "30");
            }
            Object.entries(extraParams).forEach(([key, val]) => {
                if (val !== undefined && val !== null) {
                    params.set(key, String(val));
                }
            });
            return params.toString();
        }

        function showRangeError(message) {
            if (!rangeErrorEl) return;
            if (!message) {
                rangeErrorEl.textContent = "";
                rangeErrorEl.hidden = true;
                return;
            }
            rangeErrorEl.textContent = message;
            rangeErrorEl.hidden = false;
        }

        function setStoryHeadline(key, message, hasInsight = false) {
            const el = storyEls[key];
            if (!el) return;
            el.textContent = message;
            el.classList.toggle("has-insight", Boolean(hasInsight));
        }

        function destroyChart(key) {
            if (chartInstances[key]) {
                chartInstances[key].destroy();
                chartInstances[key] = null;
            }
        }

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

        async function fetchAnalyticsJson(url, signal) {
            const response = await fetch(url, {
                method: "GET",
                headers: { Accept: "application/json" },
                credentials: "same-origin",
                signal,
            });
            const payload = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(payload.error || `HTTP ${response.status}`);
            }
            return payload;
        }

        function applySmoothUpdate(chart, replayAnimation) {
            if (!chart) return;
            if (replayAnimation) {
                chart.reset();
            }
            chart.update();
        }

        // =====================================================================
        // FLOATING CUSTOM DATE RANGE POPOVER CONTROLLER
        // =====================================================================
        function syncCustomDateInputBounds() {
            const today = new Date();
            const defaultStart = new Date(today);
            defaultStart.setDate(today.getDate() - 29);

            const todayIso = toLocalIsoDate(today);
            const defaultStartIso = toLocalIsoDate(defaultStart);

            if (startDateInput) {
                startDateInput.max = todayIso;
                startDateInput.value = filterState.start || startDateInput.value || defaultStartIso;
            }
            if (endDateInput) {
                endDateInput.max = todayIso;
                endDateInput.value = filterState.end || endDateInput.value || todayIso;
            }
        }

        function syncActiveRangeChip() {
            if (!activeRangeBtn) return;
            const isCustom = filterState.mode === "custom" && Boolean(filterState.start && filterState.end);
            activeRangeBtn.hidden = !isCustom;
            if (isCustom && activeRangeLabel) {
                activeRangeLabel.textContent = getFilterDisplayLabel(filterState);
            }
        }

        function isPopoverOpen() {
            return Boolean(customRangePopover && !customRangePopover.hidden);
        }

        function openRangePopover() {
            if (!customRangePopover) return;
            syncCustomDateInputBounds();
            showRangeError("");
            customRangePopover.hidden = false;
            if (activeRangeBtn) {
                activeRangeBtn.setAttribute("aria-expanded", "true");
            }
            if (startDateInput) {
                startDateInput.focus();
            }
        }

        function closeRangePopover(revertSelectIfUnapplied = false) {
            if (!customRangePopover) return;
            customRangePopover.hidden = true;
            showRangeError("");
            if (activeRangeBtn) {
                activeRangeBtn.setAttribute("aria-expanded", "false");
            }
            // Keep dropdown truthful if user opened "Custom Range" then cancelled
            if (revertSelectIfUnapplied && rangeFilter && filterState.mode === "preset") {
                rangeFilter.value = filterState.period || "30";
            }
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

        syncCustomDateInputBounds();
        syncActiveRangeChip();

        // =====================================================================
        // 1. PERIOD KPI SUMMARY CARDS
        // =====================================================================
        async function updateSummaryKpis(state, signal) {
            const windowLabel = getFilterDisplayLabel(state);
            const data = await fetchAnalyticsJson(
                `/api/analytics/summary?${buildFilterQuery(state)}`,
                signal
            );

            if (kpiEls.revenue) {
                kpiEls.revenue.textContent = formatPeso(data.period_revenue);
            }
            if (kpiEls.revenueSub) {
                kpiEls.revenueSub.textContent = `Paid revenue (${windowLabel})`;
            }
            if (kpiEls.orders) {
                kpiEls.orders.textContent = (Number(data.period_orders) || 0).toLocaleString("en-PH");
            }
            if (kpiEls.paidSub) {
                kpiEls.paidSub.textContent = pluralize(
                    data.paid_transactions,
                    "paid transaction",
                    "paid transactions"
                );
            }
            if (kpiEls.aov) {
                kpiEls.aov.textContent = formatPeso(data.avg_order_value);
            }
            if (kpiEls.topService) {
                kpiEls.topService.textContent = data.top_service || "No data yet";
            }
        }

        // =====================================================================
        // 2. AI SALES & DEMAND FORECAST (AREA-FILLED LINE CHART + TOGGLE PILL)
        // =====================================================================
        function updateForecastToggleStyles() {
            const isRev = chartMeta.forecast.activeMetric === "revenue";

            if (fcToggleRevenue) {
                fcToggleRevenue.setAttribute("aria-pressed", String(isRev));
                fcToggleRevenue.classList.toggle("is-active", isRev);
            }
            if (fcToggleOrders) {
                fcToggleOrders.setAttribute("aria-pressed", String(!isRev));
                fcToggleOrders.classList.toggle("is-active", !isRev);
            }
        }

        function renderDailyOutlookCards() {
            const stripEl = $("forecastDailyStrip");
            const { forecasts, activeMetric } = chartMeta.forecast;
            if (!stripEl) return;

            if (!Array.isArray(forecasts) || forecasts.length === 0) {
                stripEl.hidden = true;
                return;
            }

            const isRev = activeMetric === "revenue";
            stripEl.innerHTML = "";

            const levelMeta = {
                HIGH: { text: "Peak", cls: "is-high" },
                LOW: { text: "Light", cls: "is-low" },
                NORMAL: { text: "Normal", cls: "is-normal" },
            };

            forecasts.forEach((fc) => {
                const badgeInfo = levelMeta[fc.demand_level] || levelMeta.NORMAL;

                const card = document.createElement("div");
                card.className = "forecast-day-card";
                if (fc.demand_level === "HIGH") {
                    card.classList.add("is-high");
                }
                card.title = fc.advisory || "";

                const topRow = document.createElement("div");
                topRow.className = "forecast-day-top";

                const dayLabel = document.createElement("span");
                dayLabel.className = "forecast-day-label";
                dayLabel.textContent = `${fc.day_name} ${formatIsoDate(fc.date, false)}`;

                const pill = document.createElement("span");
                pill.className = `forecast-day-badge ${badgeInfo.cls}`;
                pill.textContent = badgeInfo.text;

                topRow.appendChild(dayLabel);
                topRow.appendChild(pill);

                const primaryVal = document.createElement("div");
                primaryVal.className = `forecast-day-value ${isRev ? "is-revenue" : "is-orders"}`;
                primaryVal.textContent = isRev
                    ? formatPesoAxis(fc.predicted_revenue)
                    : `${Math.round(Number(fc.predicted_orders) || 0)} orders`;

                const subRow = document.createElement("div");
                subRow.className = "forecast-day-sub";
                const secondaryTxt = isRev
                    ? `~${Math.round(Number(fc.predicted_orders) || 0)} orders`
                    : formatPesoAxis(fc.predicted_revenue);
                subRow.textContent = `${secondaryTxt} • ${Math.round(Number(fc.rain_prob) || 0)}% rain`;

                card.appendChild(topRow);
                card.appendChild(primaryVal);
                card.appendChild(subRow);
                stripEl.appendChild(card);
            });

            stripEl.hidden = false;
        }

        function renderActiveForecastChart(replayAnimation = false) {
            const meta = chartMeta.forecast;
            if (!meta.shortLabels.length) return;

            const canvas = showChartCanvas("forecast");
            if (!canvas) return;

            const ctx = canvas.getContext("2d");
            const isRev = meta.activeMetric === "revenue";
            const lineColor = isRev ? "#2563eb" : "#2a9d8f";
            const gridColor = isRev ? "rgba(37, 99, 235, 0.08)" : "rgba(42, 157, 143, 0.09)";

            const activeValues = isRev ? meta.revValues : meta.ordValues;
            const datasetLabel = isRev ? "Projected Order Sales" : "Projected Orders";

            const pointBorders = meta.forecasts.map((fc) =>
                fc.demand_level === "HIGH" ? "#ef4444" : lineColor
            );
            const pointRadii = meta.forecasts.map((fc) =>
                fc.demand_level === "HIGH" ? 5.5 : 4.5
            );

            const areaGradientFn = (context) => {
                const metricIsRev = chartMeta.forecast.activeMetric === "revenue";
                return metricIsRev
                    ? makeVerticalGradient(
                          context.chart,
                          "rgba(37, 99, 235, 0.34)",
                          "rgba(37, 99, 235, 0.02)",
                          "rgba(37, 99, 235, 0.16)"
                      )
                    : makeVerticalGradient(
                          context.chart,
                          "rgba(42, 157, 143, 0.36)",
                          "rgba(42, 157, 143, 0.02)",
                          "rgba(42, 157, 143, 0.18)"
                      );
            };

            if (chartInstances.forecast) {
                const existing = chartInstances.forecast;
                existing.data.labels = meta.shortLabels;
                existing.data.datasets[0].label = datasetLabel;
                existing.data.datasets[0].data = activeValues;
                existing.data.datasets[0].borderColor = lineColor;
                existing.data.datasets[0].backgroundColor = areaGradientFn;
                existing.data.datasets[0].pointBorderColor = pointBorders;
                existing.data.datasets[0].pointRadius = pointRadii;

                existing.options.scales.y.grid.color = gridColor;
                existing.options.scales.y.ticks.precision = isRev ? undefined : 0;
                existing.options.scales.y.ticks.callback = (val) =>
                    isRev ? formatPesoAxis(val) : `${val}`;

                applySmoothUpdate(existing, replayAnimation);
                return;
            }

            chartInstances.forecast = new Chart(ctx, {
                type: "line",
                data: {
                    labels: meta.shortLabels,
                    datasets: [
                        {
                            label: datasetLabel,
                            data: activeValues,
                            borderColor: lineColor,
                            backgroundColor: areaGradientFn,
                            borderWidth: 3,
                            borderDash: [6, 5],
                            pointBackgroundColor: "#ffffff",
                            pointBorderColor: pointBorders,
                            pointBorderWidth: 2.5,
                            pointRadius: pointRadii,
                            pointHoverRadius: 7,
                            fill: true,
                            tension: 0.35,
                        },
                    ],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: "index", intersect: false },
                    animation: { duration: 550, easing: "easeOutQuart" },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            ...GLASS_TOOLTIP_BASE,
                            callbacks: {
                                title: (items) => {
                                    const idx = items[0]?.dataIndex ?? 0;
                                    const fc = chartMeta.forecast.forecasts[idx];
                                    if (!fc) return "";
                                    const weatherTxt =
                                        fc.weather_code === 1
                                            ? `Rainy (${fc.rain_prob}% rain)`
                                            : `Clear/Cloudy (${fc.rain_prob}% rain)`;
                                    return `${fc.day_name}, ${formatIsoDate(fc.date, true)} • ${weatherTxt}`;
                                },
                                label: (ctxItem) => {
                                    const idx = ctxItem.dataIndex;
                                    const fc = chartMeta.forecast.forecasts[idx];
                                    if (!fc) return "";
                                    const ordNum = Number(fc.predicted_orders) || 0;
                                    return [
                                        ` Order Sales: ${formatPeso(fc.predicted_revenue)} (${formatPesoAxis(fc.revenue_lower)} – ${formatPesoAxis(fc.revenue_upper)})`,
                                        ` Orders: ${ordNum.toFixed(1)} (${fc.orders_lower}–${fc.orders_upper} orders) • ${fc.demand_level}`,
                                    ];
                                },
                                afterBody: (items) => {
                                    const idx = items[0]?.dataIndex ?? 0;
                                    const fc = chartMeta.forecast.forecasts[idx];
                                    return fc && fc.advisory ? [`\n${fc.advisory}`] : [];
                                },
                            },
                        },
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            grid: { color: gridColor },
                            ticks: {
                                color: "#4e6e6c",
                                precision: isRev ? undefined : 0,
                                callback: (val) => (isRev ? formatPesoAxis(val) : `${val}`),
                            },
                        },
                        x: {
                            grid: { display: false },
                            ticks: {
                                color: "#4e6e6c",
                                maxRotation: 0,
                            },
                        },
                    },
                },
            });
        }

        async function renderSalesForecast(signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.forecast.canvasId);
            if (!canvasEl) return;

            const badgeEl = $("forecastModelBadge");
            const totalRevEl = $("fcTotalRevenue");
            const revMaeEl = $("fcRevMaeNote");
            const totalOrdEl = $("fcTotalOrders");
            const ordMaeEl = $("fcOrdMaeNote");
            const peakDayEl = $("fcPeakDay");
            const peakSubEl = $("fcPeakSub");
            const dailyStripEl = $("forecastDailyStrip");
            const footerMetaEl = $("forecastFooterMeta");
            const advDotEl = $("forecastAdvisoryDot");
            const advTextEl = $("forecastAdvisoryText");
            const driversListEl = $("forecastDriversList");

            try {
                const data = await fetchAnalyticsJson("/api/analytics/forecast", signal);

                const rawDates = Array.isArray(data.labels) ? data.labels : [];
                const revValues = Array.isArray(data.values)
                    ? data.values.map((v) => Number(v) || 0)
                    : [];
                const ordValues = Array.isArray(data.predicted_orders)
                    ? data.predicted_orders.map((v) => Number(v) || 0)
                    : [];
                const forecasts = Array.isArray(data.forecasts) ? data.forecasts : [];

                if (!data.has_data || rawDates.length === 0) {
                    if (badgeEl) badgeEl.textContent = "Forecast unavailable";
                    if (dailyStripEl) dailyStripEl.hidden = true;
                    if (footerMetaEl) footerMetaEl.hidden = true;
                    showChartState("forecast", "Forecasting model data not available.");
                    return;
                }

                const shortLabels = rawDates.map((iso, idx) => {
                    const dayName = forecasts[idx]?.day_name ? `${forecasts[idx].day_name}, ` : "";
                    return `${dayName}${formatIsoDate(iso, false)}`;
                });

                chartMeta.forecast = {
                    ...chartMeta.forecast,
                    shortLabels,
                    forecasts,
                    revValues,
                    revMae: Number(data.revenue_mae) || 0,
                    ordValues,
                    ordMae: Number(data.orders_mae) || 0,
                };

                // Display statistically accurate R² fit metrics (not classification accuracy)
                const info = data.model_info || {};
                const revR2 = info.revenue_metrics?.R2;
                const ordR2 = info.orders_metrics?.R2;
                const activeLocation = data.location || "Shop";
                const weatherTag =
                    info.weather_source === "open-meteo-live"
                        ? `Live ${activeLocation} Weather`
                        : `Cached ${activeLocation} Weather`;
                if (badgeEl) {
                    badgeEl.textContent =
                        revR2 != null && ordR2 != null
                            ? `Random Forest • Fit R²: ${Number(revR2).toFixed(2)} Rev / ${Number(
                                  ordR2
                              ).toFixed(2)} Orders • ${weatherTag}`
                            : `Random Forest • ${weatherTag}`;
                }

                // Update 3 separated forecast stat cards
                const summary = data.summary || {};
                if (totalRevEl) totalRevEl.textContent = formatPeso(summary.total_projected_revenue);
                if (revMaeEl) revMaeEl.textContent = `Daily margin: ±${formatPesoAxis(chartMeta.forecast.revMae)}`;
                if (totalOrdEl) {
                    totalOrdEl.textContent = pluralize(summary.total_projected_orders, "order", "orders");
                }
                if (ordMaeEl) ordMaeEl.textContent = `Daily margin: ±${chartMeta.forecast.ordMae.toFixed(1)} orders`;
                if (peakDayEl) {
                    peakDayEl.textContent = summary.peak_day
                        ? `${summary.peak_day_name || ""}, ${formatIsoDate(summary.peak_day, false)}`
                        : "—";
                }
                if (peakSubEl) {
                    peakSubEl.textContent = `${formatPeso(summary.peak_revenue)} • ~${Math.round(
                        Number(summary.peak_orders) || 0
                    )} orders`;
                }

                // Update prescriptive footer advisory + top driver chips via CSS classes
                if (footerMetaEl && advTextEl && summary.primary_advisory) {
                    if (advDotEl) {
                        advDotEl.className = "forecast-advisory-dot";
                        const tone = summary.advisory_tone || "normal";
                        advDotEl.classList.add(`is-${tone}`);
                    }
                    advTextEl.textContent = summary.primary_advisory;

                    if (driversListEl && Array.isArray(info.top_drivers)) {
                        driversListEl.innerHTML = "";
                        info.top_drivers.slice(0, 3).forEach((driver) => {
                            const chip = document.createElement("span");
                            chip.className = "forecast-driver-chip";
                            chip.textContent = `${driver.label} ${Number(driver.importance_pct).toFixed(0)}%`;
                            driversListEl.appendChild(chip);
                        });
                    }
                    footerMetaEl.hidden = false;
                }

                updateForecastToggleStyles();
                renderActiveForecastChart(replayAnimation);
                renderDailyOutlookCards();
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Sales forecast error:", err);
                if (badgeEl) badgeEl.textContent = "Forecast unavailable right now";
                if (dailyStripEl) dailyStripEl.hidden = true;
                if (footerMetaEl) footerMetaEl.hidden = true;
                showChartState("forecast", "Unable to load AI forecast right now.", true);
            }
        }

        if (fcToggleRevenue) {
            fcToggleRevenue.addEventListener("click", () => {
                if (chartMeta.forecast.activeMetric === "revenue") return;
                chartMeta.forecast.activeMetric = "revenue";
                updateForecastToggleStyles();
                renderActiveForecastChart(false);
                renderDailyOutlookCards();
            });
        }

        if (fcToggleOrders) {
            fcToggleOrders.addEventListener("click", () => {
                if (chartMeta.forecast.activeMetric === "orders") return;
                chartMeta.forecast.activeMetric = "orders";
                updateForecastToggleStyles();
                renderActiveForecastChart(false);
                renderDailyOutlookCards();
            });
        }

        // =====================================================================
        // 3. SALES REVENUE TREND (GLASS AREA LINE CHART + AVERAGE BENCHMARK)
        // =====================================================================
        async function renderSalesTrend(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.sales.canvasId);
            if (!canvasEl) return;

            const windowLabel = getFilterDisplayLabel(state);
            if (salesRangeChip) {
                salesRangeChip.textContent = windowLabel;
            }

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/sales-trend?${buildFilterQuery(state)}`,
                    signal
                );

                const rawDates = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const hasData = Boolean(data.has_data) && values.some((v) => v > 0);

                if (!hasData || rawDates.length === 0) {
                    setStoryHeadline("sales", "No paid sales recorded for this period", false);
                    showChartState("sales", `No paid sales recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                const avgDaily = Number(data.avg_daily_revenue) || 0;
                const avgSeries = values.map(() => avgDaily);

                if (data.peak_day_date) {
                    setStoryHeadline(
                        "sales",
                        `Peak day: ${formatIsoDate(data.peak_day_date, false)} (${formatPeso(
                            data.peak_day_revenue
                        )}) • Daily avg: ${formatPeso(avgDaily)}`,
                        true
                    );
                } else {
                    setStoryHeadline("sales", `Daily average: ${formatPeso(avgDaily)}`, true);
                }

                const canvas = showChartCanvas("sales");
                if (!canvas) return;

                chartMeta.sales.rawDates = rawDates;
                chartMeta.sales.avgDaily = avgDaily;
                const shortLabels = rawDates.map((iso) => formatIsoDate(iso, false));
                const isCompactRange = rawDates.length <= 14;
                const pointRadius = isCompactRange ? 4 : 2.5;
                const maxTicksLimit = isCompactRange ? 7 : 8;

                if (chartInstances.sales) {
                    const existing = chartInstances.sales;
                    existing.data.labels = shortLabels;
                    existing.data.datasets[0].data = values;
                    existing.data.datasets[0].pointRadius = pointRadius;
                    existing.data.datasets[1].data = avgSeries;
                    existing.options.scales.x.ticks.maxTicksLimit = maxTicksLimit;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.sales = new Chart(canvas.getContext("2d"), {
                    type: "line",
                    data: {
                        labels: shortLabels,
                        datasets: [
                            {
                                label: "Daily Revenue",
                                data: values,
                                borderColor: "#2a9d8f",
                                backgroundColor: (context) =>
                                    makeVerticalGradient(
                                        context.chart,
                                        "rgba(42, 157, 143, 0.42)",
                                        "rgba(42, 157, 143, 0.02)",
                                        "rgba(42, 157, 143, 0.2)"
                                    ),
                                borderWidth: 3,
                                pointBackgroundColor: "#ffffff",
                                pointBorderColor: "#2a9d8f",
                                pointBorderWidth: 2,
                                pointRadius,
                                pointHoverRadius: 6,
                                fill: true,
                                tension: 0.35,
                            },
                            {
                                label: "Period Daily Average",
                                data: avgSeries,
                                borderColor: "rgba(100, 116, 139, 0.65)",
                                borderWidth: 1.75,
                                borderDash: [6, 5],
                                pointRadius: 0,
                                pointHoverRadius: 0,
                                fill: false,
                                tension: 0,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        interaction: { mode: "index", intersect: false },
                        animation: { duration: 700, easing: "easeOutQuart" },
                        plugins: {
                            legend: {
                                display: true,
                                position: "top",
                                align: "end",
                                labels: {
                                    color: "#4e6e6c",
                                    usePointStyle: true,
                                    boxWidth: 8,
                                    font: { size: 11.5, weight: "600" },
                                },
                            },
                            tooltip: {
                                ...GLASS_TOOLTIP_BASE,
                                callbacks: {
                                    title: (items) => {
                                        const idx = items[0]?.dataIndex ?? 0;
                                        return formatIsoDate(chartMeta.sales.rawDates[idx], true);
                                    },
                                    label: (ctxItem) =>
                                        ` ${ctxItem.dataset.label}: ${formatPeso(ctxItem.parsed.y)}`,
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
                setStoryHeadline("sales", "Unable to compute sales trajectory", false);
                showChartState("sales", "Unable to load sales revenue trend right now.", true);
            }
        }

        // =====================================================================
        // 4. SERVICE BREAKDOWN (DOUGHNUT CHART + REVENUE VS. VOLUME STORY)
        // =====================================================================
        async function renderServiceBreakdown(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.services.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/service-breakdown?${buildFilterQuery(state)}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || labels.length === 0 || totalRevenue <= 0) {
                    setStoryHeadline("services", "No service orders recorded in this window", false);
                    showChartState("services", `No service orders recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                // Highlight both top revenue generator and most availed service when they differ
                if (data.story) {
                    const topRev = data.story.top_revenue_service;
                    const topPct = data.story.top_revenue_share_pct;
                    const mostAvailed = data.story.most_availed_service;
                    const mostOrders = data.story.most_availed_orders;

                    if (topRev && mostAvailed && topRev !== mostAvailed) {
                        setStoryHeadline(
                            "services",
                            `${topRev} leads revenue (${topPct}%) • Most availed: ${mostAvailed} (${pluralize(
                                mostOrders,
                                "order",
                                "orders"
                            )})`,
                            true
                        );
                    } else if (data.story.headline) {
                        setStoryHeadline("services", data.story.headline, true);
                    }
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
                                borderColor: "rgba(255, 255, 255, 0.92)",
                                borderWidth: 2.5,
                                hoverOffset: 7,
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
                                ...GLASS_TOOLTIP_BASE,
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
                setStoryHeadline("services", "Unable to analyze service mix", false);
                showChartState("services", "Unable to load service breakdown right now.", true);
            }
        }

        // =====================================================================
        // 5. PEAK DAY OF THE WEEK (GLASS GRADIENT SPOTLIGHT BAR CHART)
        // =====================================================================
        async function renderPeakDays(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.peakDays.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/peak-days?${buildFilterQuery(state)}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const fullLabels = Array.isArray(data.full_labels) ? data.full_labels : labels;
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts.map((v) => Number(v) || 0) : [];
                const avgRevenues = Array.isArray(data.avg_revenues)
                    ? data.avg_revenues.map((v) => Number(v) || 0)
                    : [];

                if (!data.has_data || labels.length === 0) {
                    if (peakDaysChip) peakDaysChip.textContent = "Mon–Sun";
                    setStoryHeadline("peakDays", "No order volume recorded to identify a peak day", false);
                    showChartState("peakDays", `No orders recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                const peakIndex = Number.isInteger(data.peak_index) ? data.peak_index : -1;
                if (data.story && data.story.headline) {
                    setStoryHeadline("peakDays", data.story.headline, true);
                    if (peakDaysChip && data.story.peak_day) {
                        peakDaysChip.textContent = `Peak: ${data.story.peak_day}`;
                    }
                }

                const canvas = showChartCanvas("peakDays");
                if (!canvas) return;

                chartMeta.peakDays = {
                    fullLabels,
                    counts,
                    avgRevenues,
                    totalRev: values.reduce((sum, v) => sum + v, 0),
                    peakIndex,
                };

                // Scriptable translucent glass gradients spotlighting the peak day
                const barFillFn = (context) => {
                    const isPeak = context.dataIndex === chartMeta.peakDays.peakIndex;
                    return isPeak
                        ? makeVerticalGradient(
                              context.chart,
                              "rgba(27, 107, 97, 0.94)",
                              "rgba(42, 157, 143, 0.56)",
                              "#1b6b61"
                          )
                        : makeVerticalGradient(
                              context.chart,
                              "rgba(148, 163, 184, 0.52)",
                              "rgba(148, 163, 184, 0.18)",
                              "rgba(148, 163, 184, 0.42)"
                          );
                };

                const borderColors = values.map((_, idx) =>
                    idx === peakIndex ? "rgba(27, 107, 97, 0.95)" : "rgba(148, 163, 184, 0.48)"
                );
                const hoverColors = values.map((_, idx) =>
                    idx === peakIndex ? "rgba(20, 83, 75, 0.96)" : "rgba(42, 157, 143, 0.65)"
                );

                if (chartInstances.peakDays) {
                    const existing = chartInstances.peakDays;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = values;
                    existing.data.datasets[0].borderColor = borderColors;
                    existing.data.datasets[0].hoverBackgroundColor = hoverColors;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.peakDays = new Chart(canvas.getContext("2d"), {
                    type: "bar",
                    data: {
                        labels,
                        datasets: [
                            {
                                label: "Order Sales",
                                data: values,
                                backgroundColor: barFillFn,
                                hoverBackgroundColor: hoverColors,
                                borderColor: borderColors,
                                borderWidth: 1.25,
                                borderRadius: 9,
                                borderSkipped: false,
                                maxBarThickness: 42,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: { duration: 650, easing: "easeOutQuart" },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                ...GLASS_TOOLTIP_BASE,
                                callbacks: {
                                    title: (items) => {
                                        const idx = items[0]?.dataIndex ?? 0;
                                        return chartMeta.peakDays.fullLabels[idx] || "";
                                    },
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const rev = Number(ctxItem.parsed.y) || 0;
                                        const share =
                                            chartMeta.peakDays.totalRev > 0
                                                ? ((rev / chartMeta.peakDays.totalRev) * 100).toFixed(1)
                                                : "0.0";
                                        const orderStr = pluralize(chartMeta.peakDays.counts[idx], "order", "orders");
                                        const avgRev = chartMeta.peakDays.avgRevenues[idx] || 0;
                                        return [
                                            ` Total Sales: ${formatPeso(rev)} (${share}%)`,
                                            ` Volume: ${orderStr} • Avg/Day: ${formatPeso(avgRev)}`,
                                        ];
                                    },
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
                                    color: "#102a2a",
                                    font: { weight: "600" },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Peak days error:", err);
                setStoryHeadline("peakDays", "Unable to compute peak day of week", false);
                showChartState("peakDays", "Unable to load peak day analysis right now.", true);
            }
        }

        // =====================================================================
        // 6. BUSIEST DROP-OFF HOURS (GLASS GRADIENT SPOTLIGHT BAR CHART)
        // =====================================================================
        async function renderPeakHours(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.peakHours.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/peak-hours?${buildFilterQuery(state)}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const counts = Array.isArray(data.counts) ? data.counts.map((v) => Number(v) || 0) : [];
                const revenues = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];

                if (!data.has_data || labels.length === 0) {
                    if (peakHoursChip) peakHoursChip.textContent = "PHT";
                    setStoryHeadline("peakHours", "No drop-off timestamps recorded in this period", false);
                    showChartState("peakHours", `No hourly drop-off data ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                const peakIndex = Number.isInteger(data.peak_index) ? data.peak_index : -1;
                if (data.story && data.story.headline) {
                    setStoryHeadline("peakHours", data.story.headline, true);
                    if (peakHoursChip && data.story.peak_window) {
                        peakHoursChip.textContent = data.story.peak_window;
                    }
                }

                const canvas = showChartCanvas("peakHours");
                if (!canvas) return;

                chartMeta.peakHours = {
                    revenues,
                    totalOrders: counts.reduce((sum, c) => sum + c, 0),
                    peakIndex,
                };

                // Scriptable translucent blue gradient spotlighting busiest counter hour
                const barFillFn = (context) => {
                    const isPeak = context.dataIndex === chartMeta.peakHours.peakIndex;
                    return isPeak
                        ? makeVerticalGradient(
                              context.chart,
                              "rgba(37, 99, 235, 0.94)",
                              "rgba(59, 130, 246, 0.48)",
                              "#2563eb"
                          )
                        : makeVerticalGradient(
                              context.chart,
                              "rgba(148, 163, 184, 0.52)",
                              "rgba(148, 163, 184, 0.18)",
                              "rgba(148, 163, 184, 0.42)"
                          );
                };

                const borderColors = counts.map((_, idx) =>
                    idx === peakIndex ? "rgba(37, 99, 235, 0.95)" : "rgba(148, 163, 184, 0.48)"
                );
                const hoverColors = counts.map((_, idx) =>
                    idx === peakIndex ? "rgba(29, 78, 216, 0.96)" : "rgba(59, 130, 246, 0.62)"
                );

                if (chartInstances.peakHours) {
                    const existing = chartInstances.peakHours;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = counts;
                    existing.data.datasets[0].borderColor = borderColors;
                    existing.data.datasets[0].hoverBackgroundColor = hoverColors;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.peakHours = new Chart(canvas.getContext("2d"), {
                    type: "bar",
                    data: {
                        labels,
                        datasets: [
                            {
                                label: "Orders Dropped Off",
                                data: counts,
                                backgroundColor: barFillFn,
                                hoverBackgroundColor: hoverColors,
                                borderColor: borderColors,
                                borderWidth: 1.25,
                                borderRadius: 8,
                                borderSkipped: false,
                                maxBarThickness: 32,
                            },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        animation: { duration: 650, easing: "easeOutQuart" },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                ...GLASS_TOOLTIP_BASE,
                                callbacks: {
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const cnt = Number(ctxItem.parsed.y) || 0;
                                        const share =
                                            chartMeta.peakHours.totalOrders > 0
                                                ? ((cnt / chartMeta.peakHours.totalOrders) * 100).toFixed(1)
                                                : "0.0";
                                        const rev = chartMeta.peakHours.revenues[idx] || 0;
                                        return [
                                            ` Drop-Offs: ${pluralize(cnt, "order", "orders")} (${share}%)`,
                                            ` Order Value: ${formatPeso(rev)}`,
                                        ];
                                    },
                                },
                            },
                        },
                        scales: {
                            y: {
                                beginAtZero: true,
                                grid: { color: "rgba(37, 99, 235, 0.08)" },
                                ticks: {
                                    color: "#4e6e6c",
                                    precision: 0,
                                },
                            },
                            x: {
                                grid: { display: false },
                                ticks: {
                                    color: "#4e6e6c",
                                    autoSkip: true,
                                    maxRotation: 0,
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Peak hours error:", err);
                setStoryHeadline("peakHours", "Unable to analyze hourly counter traffic", false);
                showChartState("peakHours", "Unable to load drop-off hours right now.", true);
            }
        }

        // =====================================================================
        // 7. PAYMENT METHOD DISTRIBUTION (COHESIVE DOUGHNUT CHART)
        // =====================================================================
        async function renderPaymentMethods(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.payments.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/payment-methods?${buildFilterQuery(state)}`,
                    signal
                );
                const rawLabels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];
                const totalRevenue = values.reduce((sum, val) => sum + val, 0);

                if (!data.has_data || rawLabels.length === 0 || totalRevenue <= 0) {
                    setStoryHeadline("payments", "No paid transactions recorded in this window", false);
                    showChartState("payments", `No paid transactions recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                if (data.story && data.story.headline) {
                    setStoryHeadline("payments", data.story.headline, true);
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
                    type: "doughnut",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: values,
                                backgroundColor: colors,
                                borderColor: "rgba(255, 255, 255, 0.92)",
                                borderWidth: 2.5,
                                hoverOffset: 7,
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
                                ...GLASS_TOOLTIP_BASE,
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
                setStoryHeadline("payments", "Unable to analyze payment methods", false);
                showChartState("payments", "Unable to load payment method distribution right now.", true);
            }
        }

        // =====================================================================
        // 8. NEW VS. REPEAT CUSTOMERS (RETENTION DOUGHNUT CHART)
        // =====================================================================
        async function renderCustomerRetention(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.retention.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/customer-retention?${buildFilterQuery(state)}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const counts = Array.isArray(data.counts) ? data.counts.map((v) => Number(v) || 0) : [];
                const revenues = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const customers = Array.isArray(data.customers)
                    ? data.customers.map((v) => Number(v) || 0)
                    : [];
                const totalOrders = counts.reduce((sum, c) => sum + c, 0);

                if (!data.has_data || labels.length === 0 || totalOrders <= 0) {
                    if (customerRetentionChip) customerRetentionChip.textContent = "Loyalty";
                    setStoryHeadline("retention", "No customer order history in this period", false);
                    showChartState("retention", `No customer orders recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                if (data.story && data.story.headline) {
                    setStoryHeadline("retention", data.story.headline, true);
                    if (customerRetentionChip) {
                        customerRetentionChip.textContent = `${data.story.repeat_order_share_pct}% Repeat`;
                    }
                }

                const canvas = showChartCanvas("retention");
                if (!canvas) return;

                chartMeta.retention = { revenues, customers, totalOrders };

                if (chartInstances.retention) {
                    const existing = chartInstances.retention;
                    existing.data.labels = labels;
                    existing.data.datasets[0].data = counts;
                    applySmoothUpdate(existing, replayAnimation);
                    return;
                }

                chartInstances.retention = new Chart(canvas.getContext("2d"), {
                    type: "doughnut",
                    data: {
                        labels,
                        datasets: [
                            {
                                data: counts,
                                backgroundColor: RETENTION_PALETTE,
                                borderColor: "rgba(255, 255, 255, 0.92)",
                                borderWidth: 2.5,
                                hoverOffset: 7,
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
                                ...GLASS_TOOLTIP_BASE,
                                callbacks: {
                                    label: (ctxItem) => {
                                        const idx = ctxItem.dataIndex;
                                        const cnt = Number(ctxItem.parsed) || 0;
                                        const total = chartMeta.retention.totalOrders;
                                        const pct = total > 0 ? ((cnt / total) * 100).toFixed(1) : "0.0";
                                        const custStr = pluralize(
                                            chartMeta.retention.customers[idx],
                                            "customer",
                                            "customers"
                                        );
                                        const rev = chartMeta.retention.revenues[idx] || 0;
                                        return [
                                            ` ${ctxItem.label}: ${pluralize(cnt, "order", "orders")} (${pct}%)`,
                                            ` ${custStr} • Sales: ${formatPeso(rev)}`,
                                        ];
                                    },
                                },
                            },
                        },
                    },
                });
            } catch (err) {
                if (err.name === "AbortError") return;
                console.error("[Analytics] Customer retention error:", err);
                setStoryHeadline("retention", "Unable to compute customer retention", false);
                showChartState("retention", "Unable to load customer retention right now.", true);
            }
        }

        // =====================================================================
        // 9. TOP 5 CUSTOMERS BY SPENDING (GLASS GRADIENT HORIZONTAL BAR CHART)
        // =====================================================================
        async function renderTopCustomers(state, signal, replayAnimation = false) {
            const canvasEl = $(chartConfigs.customers.canvasId);
            if (!canvasEl) return;

            try {
                const data = await fetchAnalyticsJson(
                    `/api/analytics/top-customers?${buildFilterQuery(state, { limit: 5 })}`,
                    signal
                );
                const labels = Array.isArray(data.labels) ? data.labels : [];
                const values = Array.isArray(data.values) ? data.values.map((v) => Number(v) || 0) : [];
                const counts = Array.isArray(data.counts) ? data.counts : [];

                if (!data.has_data || labels.length === 0) {
                    setStoryHeadline("customers", "No paid customer history recorded in this window", false);
                    showChartState("customers", `No paid customer orders recorded ${getEmptyWindowPhrase(state)}.`);
                    return;
                }

                if (data.story && data.story.headline) {
                    setStoryHeadline("customers", data.story.headline, true);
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
                                backgroundColor: (context) =>
                                    makeHorizontalGradient(
                                        context.chart,
                                        "rgba(42, 157, 143, 0.56)",
                                        "rgba(27, 107, 97, 0.94)",
                                        "rgba(42, 157, 143, 0.84)"
                                    ),
                                hoverBackgroundColor: "#1b6b61",
                                borderColor: "rgba(27, 107, 97, 0.85)",
                                borderWidth: 1.25,
                                borderRadius: 9,
                                borderSkipped: false,
                                maxBarThickness: 32,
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
                                ...GLASS_TOOLTIP_BASE,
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
                setStoryHeadline("customers", "Unable to load customer leaderboard", false);
                showChartState("customers", "Unable to load top customers right now.", true);
            }
        }

        // =====================================================================
        // 10. GLOBAL ORCHESTRATOR (PRESETS, FLOATING POPOVER & REFRESH)
        // =====================================================================
        function setRefreshingState(isRefreshing) {
            if (!refreshBtn) return;
            refreshBtn.disabled = isRefreshing;
            refreshBtn.classList.toggle("is-refreshing", isRefreshing);
        }

        async function loadAllAnalytics(state, replayAnimation = false) {
            if (activeController) {
                activeController.abort();
            }
            const controller = new AbortController();
            activeController = controller;

            const windowLabel = getFilterDisplayLabel(state);
            setRefreshingState(true);
            if (lastUpdatedEl) {
                lastUpdatedEl.textContent = `Syncing ${windowLabel} analytics...`;
            }

            try {
                await Promise.allSettled([
                    updateSummaryKpis(state, controller.signal),
                    renderSalesForecast(controller.signal, replayAnimation),
                    renderSalesTrend(state, controller.signal, replayAnimation),
                    renderServiceBreakdown(state, controller.signal, replayAnimation),
                    renderPeakDays(state, controller.signal, replayAnimation),
                    renderPeakHours(state, controller.signal, replayAnimation),
                    renderPaymentMethods(state, controller.signal, replayAnimation),
                    renderCustomerRetention(state, controller.signal, replayAnimation),
                    renderTopCustomers(state, controller.signal, replayAnimation),
                ]);

                if (activeController === controller && lastUpdatedEl) {
                    const nowStr = new Date().toLocaleTimeString("en-PH", {
                        hour: "numeric",
                        minute: "2-digit",
                        second: "2-digit",
                        hour12: true,
                    });
                    lastUpdatedEl.textContent = `Showing ${windowLabel} • Last updated ${nowStr}`;
                }
            } finally {
                if (activeController === controller) {
                    setRefreshingState(false);
                }
            }
        }

        function applyCustomDateRange(replayAnimation = false) {
            const startVal = startDateInput ? startDateInput.value.trim() : "";
            const endVal = endDateInput ? endDateInput.value.trim() : "";

            if (!startVal || !endVal) {
                showRangeError("Please select both a start date and an end date.");
                return false;
            }
            if (startVal > endVal) {
                showRangeError("Start date cannot be later than end date.");
                return false;
            }

            const startMs = Date.parse(`${startVal}T00:00:00`);
            const endMs = Date.parse(`${endVal}T00:00:00`);
            const spanDays = Math.round((endMs - startMs) / 86400000) + 1;
            if (spanDays > 1096) {
                showRangeError("Custom date range cannot exceed 3 years.");
                return false;
            }

            filterState.mode = "custom";
            filterState.period = "custom";
            filterState.start = startVal;
            filterState.end = endVal;

            if (rangeFilter) {
                rangeFilter.value = "custom";
            }
            syncActiveRangeChip();
            closeRangePopover(false);
            loadAllAnalytics({ ...filterState }, replayAnimation);
            return true;
        }

        if (rangeFilter) {
            rangeFilter.addEventListener("change", () => {
                const selected = rangeFilter.value || "30";

                if (selected === "custom") {
                    openRangePopover();
                    return;
                }

                filterState.mode = "preset";
                filterState.period = selected;
                filterState.start = "";
                filterState.end = "";
                syncActiveRangeChip();
                closeRangePopover(false);
                loadAllAnalytics({ ...filterState }, false);
            });
        }

        if (activeRangeBtn) {
            activeRangeBtn.addEventListener("click", (event) => {
                event.stopPropagation();
                if (isPopoverOpen()) {
                    closeRangePopover(false);
                } else {
                    openRangePopover();
                }
            });
        }

        if (applyRangeBtn) {
            applyRangeBtn.addEventListener("click", () => {
                applyCustomDateRange(false);
            });
        }

        [closeRangeBtn, cancelRangeBtn].forEach((btn) => {
            if (!btn) return;
            btn.addEventListener("click", () => {
                closeRangePopover(true);
            });
        });

        // Allow pressing Enter inside either date input to trigger Apply smoothly
        [startDateInput, endDateInput].forEach((inputEl) => {
            if (!inputEl) return;
            inputEl.addEventListener("keydown", (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    applyCustomDateRange(false);
                }
            });
        });

        // Dismiss popover cleanly on outside click or Escape key
        document.addEventListener("click", (event) => {
            if (!isPopoverOpen()) return;
            const target = event.target;
            const clickedInsidePopover = customRangePopover.contains(target);
            const clickedChip = activeRangeBtn && activeRangeBtn.contains(target);
            const clickedSelect = rangeFilter && rangeFilter.contains(target);

            if (!clickedInsidePopover && !clickedChip && !clickedSelect) {
                closeRangePopover(true);
            }
        });

        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && isPopoverOpen()) {
                closeRangePopover(true);
            }
        });

        if (refreshBtn) {
            refreshBtn.addEventListener("click", () => {
                loadAllAnalytics({ ...filterState }, true);
            });
        }

        // Initial page load
        loadAllAnalytics({ ...filterState }, false);
    });
})();