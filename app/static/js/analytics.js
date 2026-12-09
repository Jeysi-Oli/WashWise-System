/*
SCRIPT: app/static/js/analytics.js
DESCRIPTION: Handle client-side behavior for the analytics interface.
*/

(() => {
    "use strict";

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const rangeFilter = $("analyticsRangeFilter");
        const refreshBtn = $("analyticsRefreshBtn");
        const lastUpdatedEl = $("analyticsLastUpdated");
        const salesRangeChip = $("salesRangeChip");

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

        // Mutable metadata store so toggle switches & tooltip callbacks stay instant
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

        function getPeriodLabel(period) {
            return PERIOD_LABELS[String(period)] || `Last ${period} Days`;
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

        function pluralize(count, singular, plural) {
            const n = Number(count) || 0;
            return `${n.toLocaleString("en-PH")} ${n === 1 ? singular : plural}`;
        }

        function buildColors(count, sourcePalette) {
            return Array.from({ length: count }, (_, idx) => sourcePalette[idx % sourcePalette.length]);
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
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            return response.json();
        }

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
        // 2. AI SALES & DEMAND FORECAST (AREA-FILLED LINE CHART + TOGGLE PILL)
        // =====================================================================
        function updateForecastToggleStyles() {
            const isRev = chartMeta.forecast.activeMetric === "revenue";
            const activeStyle = (bg) => ({
                background: bg,
                color: "#ffffff",
                boxShadow: "0 1px 2px rgba(15, 23, 42, 0.12)",
            });
            const idleStyle = {
                background: "transparent",
                color: "#475569",
                boxShadow: "none",
            };

            if (fcToggleRevenue) {
                fcToggleRevenue.setAttribute("aria-pressed", String(isRev));
                Object.assign(fcToggleRevenue.style, isRev ? activeStyle("#2563eb") : idleStyle);
            }
            if (fcToggleOrders) {
                fcToggleOrders.setAttribute("aria-pressed", String(!isRev));
                Object.assign(fcToggleOrders.style, !isRev ? activeStyle("#2a9d8f") : idleStyle);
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

            const levelBadges = {
                HIGH: { text: "Peak", bg: "#fef2f2", color: "#dc2626" },
                LOW: { text: "Light", bg: "#f0fdfa", color: "#0f766e" },
                NORMAL: { text: "Normal", bg: "#f1f5f9", color: "#64748b" },
            };

            forecasts.forEach((fc) => {
                const badge = levelBadges[fc.demand_level] || levelBadges.NORMAL;
                const card = document.createElement("div");
                card.style.cssText =
                    "background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:3px;";
                if (fc.demand_level === "HIGH") {
                    card.style.borderColor = "#fecaca";
                    card.style.background = "#fffcfc";
                }
                card.title = fc.advisory || "";

                const topRow = document.createElement("div");
                topRow.style.cssText = "display:flex;justify-content:space-between;align-items:center;gap:4px;";

                const dayLabel = document.createElement("span");
                dayLabel.style.cssText = "font-size:11.5px;font-weight:700;color:#1e293b;";
                dayLabel.textContent = `${fc.day_name} ${formatIsoDate(fc.date, false)}`;

                const pill = document.createElement("span");
                pill.style.cssText = `font-size:10px;font-weight:700;padding:1px 6px;border-radius:999px;background:${badge.bg};color:${badge.color};`;
                pill.textContent = badge.text;

                topRow.appendChild(dayLabel);
                topRow.appendChild(pill);

                const primaryVal = document.createElement("div");
                primaryVal.style.cssText = `font-size:14.5px;font-weight:700;color:${isRev ? "#1d4ed8" : "#0f766e"};margin-top:2px;`;
                primaryVal.textContent = isRev
                    ? formatPesoAxis(fc.predicted_revenue)
                    : `${Math.round(Number(fc.predicted_orders) || 0)} orders`;

                const subRow = document.createElement("div");
                subRow.style.cssText = "font-size:11px;color:#64748b;";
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

        function buildForecastGradient(ctx, isRev) {
            const grad = ctx.createLinearGradient(0, 0, 0, 290);
            if (isRev) {
                grad.addColorStop(0, "rgba(37, 99, 235, 0.34)");
                grad.addColorStop(1, "rgba(37, 99, 235, 0.0)");
            } else {
                grad.addColorStop(0, "rgba(42, 157, 143, 0.36)");
                grad.addColorStop(1, "rgba(42, 157, 143, 0.0)");
            }
            return grad;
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
            const fillGradient = buildForecastGradient(ctx, isRev);

            const activeValues = isRev ? meta.revValues : meta.ordValues;
            const datasetLabel = isRev ? "Projected Revenue" : "Projected Orders";

            const pointBorders = meta.forecasts.map((fc) =>
                fc.demand_level === "HIGH" ? "#ef4444" : lineColor
            );
            const pointRadii = meta.forecasts.map((fc) =>
                fc.demand_level === "HIGH" ? 5.5 : 4.5
            );

            if (chartInstances.forecast) {
                const existing = chartInstances.forecast;
                existing.data.labels = meta.shortLabels;
                existing.data.datasets[0].label = datasetLabel;
                existing.data.datasets[0].data = activeValues;
                existing.data.datasets[0].borderColor = lineColor;
                existing.data.datasets[0].backgroundColor = fillGradient;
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
                            backgroundColor: fillGradient,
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
                            backgroundColor: "#0f172a",
                            padding: 12,
                            cornerRadius: 10,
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
                                        ` Sales: ${formatPeso(fc.predicted_revenue)} (${formatPesoAxis(fc.revenue_lower)} – ${formatPesoAxis(fc.revenue_upper)})`,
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

                // Clean subtitle with model accuracy & weather source
                const info = data.model_info || {};
                const revR2 = info.revenue_metrics?.R2;
                const ordR2 = info.orders_metrics?.R2;
                const weatherTag =
                    info.weather_source === "open-meteo-live"
                        ? "Live Batangas Weather"
                        : "Cached Weather";
                if (badgeEl) {
                    badgeEl.textContent =
                        revR2 != null && ordR2 != null
                            ? `Random Forest • ${Math.round(Number(revR2) * 100)}% Rev / ${Math.round(
                                  Number(ordR2) * 100
                              )}% Orders Accuracy • ${weatherTag}`
                            : `Random Forest • ${weatherTag}`;
                }

                // Update 3-column summary strip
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

                // Update minimalist footer advisory + top driver chips
                if (footerMetaEl && advTextEl && summary.primary_advisory) {
                    const dotColors = {
                        high: "#ef4444",
                        low: "#0d9488",
                        normal: "#2563eb",
                    };
                    if (advDotEl) {
                        advDotEl.style.background = dotColors[summary.advisory_tone] || dotColors.normal;
                    }
                    advTextEl.textContent = summary.primary_advisory;

                    if (driversListEl && Array.isArray(info.top_drivers)) {
                        driversListEl.innerHTML = "";
                        info.top_drivers.slice(0, 3).forEach((driver) => {
                            const chip = document.createElement("span");
                            chip.style.cssText =
                                "background:#f8fafc;border:1px solid #e2e8f0;border-radius:999px;padding:2px 8px;font-weight:600;color:#475569;";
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
                    renderSalesForecast(controller.signal, replayAnimation),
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