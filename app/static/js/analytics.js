/* ==========================================================================
   MODULE: app/static/js/analytics.js
   DESCRIPTION: Renders the 4 interactive Chart.js Business Analytics graphs
                on the Owner Dashboard:
                1. Sales Revenue Trend (Line Chart)
                2. Service Breakdown (Doughnut Chart)
                3. Payment Method Distribution (Pie Chart)
                4. Top 5 Customers by Spending (Horizontal Bar Chart)
   ========================================================================== */

document.addEventListener('DOMContentLoaded', () => {
    if (typeof Chart === 'undefined') return;

    const formatPeso = (val) => {
        const num = Number(val) || 0;
        return '₱' + num.toLocaleString('en-PH', {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2
        });
    };

    const palette = ['#2a9d8f', '#3b82f6', '#10b981', '#f59e0b', '#6366f1', '#64748b'];
    let salesChart = null;

    // 1. Sales Trend Line Chart
    async function renderSalesTrend(days = 30) {
        const canvas = document.getElementById('salesTrendChart');
        if (!canvas) return;

        try {
            const res = await fetch(`/api/analytics/sales-trend?days=${days}`);
            if (!res.ok) return;
            const data = await res.json();

            const ctx = canvas.getContext('2d');
            const gradient = ctx.createLinearGradient(0, 0, 0, 290);
            gradient.addColorStop(0, 'rgba(42, 157, 143, 0.45)');
            gradient.addColorStop(1, 'rgba(42, 157, 143, 0.0)');

            if (salesChart) salesChart.destroy();

            salesChart = new Chart(ctx, {
                type: 'line',
                data: {
                    labels: data.labels.length ? data.labels : ['No Sales Yet'],
                    datasets: [{
                        label: 'Daily Revenue',
                        data: data.values.length ? data.values : [0],
                        borderColor: '#2a9d8f',
                        backgroundColor: gradient,
                        borderWidth: 3,
                        pointBackgroundColor: '#ffffff',
                        pointBorderColor: '#2a9d8f',
                        pointBorderWidth: 2.5,
                        pointRadius: 4,
                        pointHoverRadius: 6,
                        fill: true,
                        tension: 0.38
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: { duration: 850, easing: 'easeOutQuart' },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: '#102a2a',
                            padding: 10,
                            cornerRadius: 8,
                            callbacks: {
                                label: (c) => ' ' + formatPeso(c.parsed.y)
                            }
                        }
                    },
                    scales: {
                        y: {
                            beginAtZero: true,
                            grid: { color: 'rgba(42, 157, 143, 0.1)' },
                            ticks: {
                                color: '#4e6e6c',
                                callback: (v) => '₱' + v
                            }
                        },
                        x: {
                            grid: { display: false },
                            ticks: { color: '#4e6e6c' }
                        }
                    }
                }
            });
        } catch (err) {
            console.error('[Analytics] Sales trend error:', err);
        }
    }

    // 2. Service Breakdown Doughnut Chart
    async function renderServiceBreakdown() {
        const canvas = document.getElementById('serviceBreakdownChart');
        if (!canvas) return;

        try {
            const res = await fetch('/api/analytics/service-breakdown');
            if (!res.ok) return;
            const data = await res.json();

            new Chart(canvas.getContext('2d'), {
                type: 'doughnut',
                data: {
                    labels: data.labels.length ? data.labels : ['No Orders Yet'],
                    datasets: [{
                        data: data.values.length ? data.values : [1],
                        backgroundColor: data.values.length ? palette : ['rgba(148, 163, 184, 0.25)'],
                        borderColor: '#ffffff',
                        borderWidth: 2
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: '64%',
                    animation: { animateScale: true, duration: 850 },
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: { color: '#102a2a', font: { weight: '600' } }
                        },
                        tooltip: {
                            backgroundColor: '#102a2a',
                            callbacks: {
                                label: (c) => ` ${c.label}: ${formatPeso(c.parsed)}`
                            }
                        }
                    }
                }
            });
        } catch (err) {
            console.error('[Analytics] Service breakdown error:', err);
        }
    }

    // 3. Payment Method Distribution Pie Chart
    async function renderPaymentMethods() {
        const canvas = document.getElementById('paymentMethodsChart');
        if (!canvas) return;

        try {
            const res = await fetch('/api/analytics/payment-methods');
            if (!res.ok) return;
            const data = await res.json();

            const labels = data.labels.map(l => l.replace('_', ' ').toUpperCase());
            new Chart(canvas.getContext('2d'), {
                type: 'pie',
                data: {
                    labels: labels.length ? labels : ['No Payments Yet'],
                    datasets: [{
                        data: data.values.length ? data.values : [1],
                        backgroundColor: data.values.length
                            ? ['#10b981', '#3b82f6', '#2a9d8f', '#f59e0b']
                            : ['rgba(148, 163, 184, 0.25)'],
                        borderColor: '#ffffff',
                        borderWidth: 2
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: { animateRotate: true, duration: 850 },
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: { color: '#102a2a', font: { weight: '600' } }
                        },
                        tooltip: {
                            backgroundColor: '#102a2a',
                            callbacks: {
                                label: (c) => ` ${c.label}: ${formatPeso(c.parsed)}`
                            }
                        }
                    }
                }
            });
        } catch (err) {
            console.error('[Analytics] Payment methods error:', err);
        }
    }

    // 4. Top 5 Customers Horizontal Bar Chart
    async function renderTopCustomers() {
        const canvas = document.getElementById('topCustomersChart');
        if (!canvas) return;

        try {
            const res = await fetch('/api/analytics/top-customers');
            if (!res.ok) return;
            const data = await res.json();

            new Chart(canvas.getContext('2d'), {
                type: 'bar',
                data: {
                    labels: data.labels.length ? data.labels : ['No Customers Yet'],
                    datasets: [{
                        label: 'Total Spent',
                        data: data.values.length ? data.values : [0],
                        backgroundColor: 'rgba(42, 157, 143, 0.82)',
                        borderColor: '#1b6b61',
                        borderWidth: 1.5,
                        borderRadius: 8
                    }]
                },
                options: {
                    indexAxis: 'y',
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: { duration: 850 },
                    plugins: {
                        legend: { display: false },
                        tooltip: {
                            backgroundColor: '#102a2a',
                            callbacks: {
                                label: (c) => ' Total Spent: ' + formatPeso(c.parsed.x)
                            }
                        }
                    },
                    scales: {
                        x: {
                            beginAtZero: true,
                            grid: { color: 'rgba(42, 157, 143, 0.1)' },
                            ticks: {
                                color: '#4e6e6c',
                                callback: (v) => '₱' + v
                            }
                        },
                        y: {
                            grid: { display: false },
                            ticks: { color: '#102a2a', font: { weight: '600' } }
                        }
                    }
                }
            });
        } catch (err) {
            console.error('[Analytics] Top customers error:', err);
        }
    }

    const filterSelect = document.getElementById('salesRangeFilter');
    if (filterSelect) {
        filterSelect.addEventListener('change', () => {
            renderSalesTrend(parseInt(filterSelect.value, 10) || 30);
        });
    }

    renderSalesTrend(30);
    renderServiceBreakdown();
    renderPaymentMethods();
    renderTopCustomers();
});