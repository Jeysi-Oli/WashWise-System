/**
 * ============================================================================
 * MODULE: app/static/js/payments.js
 * DESCRIPTION: Counter POS controller for WashWise Payments.
 *              - Custom 3-line searchable dropdowns (Unpaid Orders & Methods)
 *              - Exact cent-based live Change calculator for Cash
 *              - Automated Xendit GCash Checkout Modal (Scannable QR, Direct
 *                Link, and Live Server-Side Verification with CSRF protection)
 *              - Manual GCash fallback with Shop QR enlargement
 *              - Official Itemized E-Receipt Modal with Hybrid Web/Offline QR
 *                toggle, Zoom Modal, and Printable Thermal Receipt view
 * ============================================================================
 */

(() => {
    "use strict";

    // --- DOM References: Main Payment Form ---
    const paymentForm = document.getElementById("paymentForm");
    if (!paymentForm) return;

    const csrfInput = paymentForm.querySelector('input[name="csrf_token"]');
    const orderSearch = document.getElementById("order_search");
    const orderIdInput = document.getElementById("order_id");
    const orderList = document.getElementById("order_list");

    const methodSearch = document.getElementById("method_search");
    const methodInput = document.getElementById("payment_method");
    const methodList = document.getElementById("method_list");

    const amountTenderedInput = document.getElementById("amount_tendered");
    const changeDisplay = document.getElementById("change_display");
    const refInput = document.getElementById("transaction_reference");
    const refHint = document.getElementById("refHint");
    const xenditInfoPanel = document.getElementById("xenditInfoPanel");
    const gcashQrPanel = document.getElementById("gcashQrPanel");
    const shopGcashQrBtn = document.getElementById("shopGcashQrBtn");
    const paymentBtn = document.getElementById("paymentBtn");

    // --- DOM References: Xendit Checkout Modal ---
    const xenditModal = document.getElementById("xenditCheckoutModal");
    const xenditOrderNum = document.getElementById("xenditOrderNum");
    const xenditCustomer = document.getElementById("xenditCustomer");
    const xenditInvoiceId = document.getElementById("xenditInvoiceId");
    const xenditAmount = document.getElementById("xenditAmount");
    const xenditQrTrigger = document.getElementById("xenditQrTrigger");
    const xenditQrCanvas = document.getElementById("xenditQrCanvas");
    const xenditOpenLinkBtn = document.getElementById("xenditOpenLinkBtn");
    const xenditStatusMsg = document.getElementById("xenditStatusMsg");
    const closeXenditModalBtn = document.getElementById("closeXenditModal");
    const verifyXenditBtn = document.getElementById("verifyXenditBtn");

    // --- DOM References: Official E-Receipt Modal ---
    const receiptModal = document.getElementById("eReceiptModal");
    const rcptId = document.getElementById("rcptId");
    const rcptOrderNum = document.getElementById("rcptOrderNum");
    const rcptDate = document.getElementById("rcptDate");
    const rcptCustomer = document.getElementById("rcptCustomer");
    const rcptPhone = document.getElementById("rcptPhone");
    const rcptMethod = document.getElementById("rcptMethod");
    const rcptRef = document.getElementById("rcptRef");
    const rcptCashier = document.getElementById("rcptCashier");
    const rcptAmount = document.getElementById("rcptAmount");
    const rcptItemsList = document.getElementById("rcptItemsList");
    const qrModeWebBtn = document.getElementById("qrModeWebBtn");
    const qrModeOfflineBtn = document.getElementById("qrModeOfflineBtn");
    const receiptQrTrigger = document.getElementById("receiptQrTrigger");
    const rcptQrCanvas = document.getElementById("rcptQrCanvas");
    const rcptQrModeNote = document.getElementById("rcptQrModeNote");
    const printReceiptBtn = document.getElementById("printReceiptBtn");
    const closeReceiptModalBtn = document.getElementById("closeReceiptModal");

    // --- DOM References: Reusable QR Zoom Modal ---
    const qrZoomModal = document.getElementById("qrZoomModal");
    const qrZoomTitle = document.getElementById("qrZoomTitle");
    const qrZoomImg = document.getElementById("qrZoomImg");
    const qrZoomCanvas = document.getElementById("qrZoomCanvas");
    const qrZoomCaption = document.getElementById("qrZoomCaption");
    const closeQrZoomModalBtn = document.getElementById("closeQrZoomModal");

    // --- Application State ---
    const state = {
        selectedOrder: null,     // { id, orderNumber, label, amountCents, amountFormatted, status }
        selectedMethod: "",      // "cash" | "gcash_xendit" | "gcash"
        isSubmitting: false,
        xenditSession: null,     // { orderId, orderNumber, customerName, amountFormatted, invoiceId, invoiceUrl }
        receiptData: null,       // Active E-Receipt snapshot
        receiptQrMode: "web",    // "web" | "offline"
    };

    const QRIOUS_CDN = "https://cdn.jsdelivr.net/npm/qrious@4.0.2/dist/qrious.min.js";
    let qrLibPromise = null;

    // ========================================================================
    // 1. UTILITY HELPERS (Exact Cent Math, Escaping, CSRF & QR Rendering)
    // ========================================================================

    function getCsrfToken() {
        if (csrfInput && csrfInput.value) return csrfInput.value.trim();
        const meta = document.querySelector('meta[name="csrf-token"]');
        return meta ? (meta.getAttribute("content") || "").trim() : "";
    }

    function toCents(rawValue) {
        const cleaned = String(rawValue ?? "")
            .replace(/[₱,\s]/g, "")
            .trim();
        if (!cleaned) return NaN;
        const parsed = Number(cleaned);
        if (!Number.isFinite(parsed) || parsed < 0) return NaN;
        return Math.round(parsed * 100);
    }

    function formatPesoFromCents(cents) {
        const safeCents = Number.isFinite(cents) ? cents : 0;
        return (
            "₱" +
            (safeCents / 100).toLocaleString("en-PH", {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
            })
        );
    }

    function formatPlainDecimalFromCents(cents) {
        const safeCents = Number.isFinite(cents) ? cents : 0;
        return (safeCents / 100).toFixed(2);
    }

    function escapeHtml(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    /**
     * Ensures a client-side canvas QR library (QRious or QRCode.toCanvas) is
     * available. Uses any already-loaded library first for instant offline rendering.
     */
    function ensureQrLibrary() {
        if (typeof window.QRious === "function") {
            return Promise.resolve("qrious");
        }
        if (window.QRCode && typeof window.QRCode.toCanvas === "function") {
            return Promise.resolve("qrcode");
        }
        if (qrLibPromise) return qrLibPromise;

        qrLibPromise = new Promise((resolve) => {
            const script = document.createElement("script");
            script.src = QRIOUS_CDN;
            script.async = true;
            script.onload = () => {
                resolve(typeof window.QRious === "function" ? "qrious" : "fallback");
            };
            script.onerror = () => resolve("fallback");
            document.head.appendChild(script);
        });
        return qrLibPromise;
    }

    /**
     * Renders a high-contrast QR code onto a target <canvas>.
     */
    async function renderQrToCanvas(canvas, text, size = 148) {
        if (!canvas || !text) return;

        const engine = await ensureQrLibrary();
        canvas.width = size;
        canvas.height = size;

        try {
            if (engine === "qrious" && typeof window.QRious === "function") {
                new window.QRious({
                    element: canvas,
                    value: text,
                    size,
                    level: "M",
                    background: "#ffffff",
                    foreground: "#0f172a",
                });
                return;
            }

            if (engine === "qrcode" && window.QRCode && typeof window.QRCode.toCanvas === "function") {
                await window.QRCode.toCanvas(canvas, text, {
                    width: size,
                    margin: 1,
                    color: { dark: "#0f172a", light: "#ffffff" },
                });
                return;
            }
        } catch (err) {
            console.error("[QR] Local QR render failed, switching to fallback:", err);
        }

        // Network fallback if local script could not load
        const ctx = canvas.getContext("2d");
        if (!ctx) return;
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(0, 0, size, size);

        const img = new Image();
        img.crossOrigin = "anonymous";
        img.onload = () => {
            ctx.drawImage(img, 0, 0, size, size);
        };
        img.onerror = () => {
            ctx.fillStyle = "#64748b";
            ctx.font = "12px sans-serif";
            ctx.textAlign = "center";
            ctx.fillText("QR unavailable", size / 2, size / 2);
        };
        img.src = `https://api.qrserver.com/v1/create-qr-code/?size=${size}x${size}&data=${encodeURIComponent(text)}`;
    }

    // ========================================================================
    // 2. CUSTOM SEARCHABLE DROPDOWNS (Unpaid Orders & Payment Methods)
    // ========================================================================

    function closeAllDropdowns() {
        if (orderList) orderList.hidden = true;
        if (methodList) methodList.hidden = true;
    }

    function filterDropdownList(listEl, query) {
        if (!listEl) return;
        const normalized = (query || "").trim().toLowerCase();
        const items = listEl.querySelectorAll(".searchable-item");
        const emptyEl = listEl.querySelector(".searchable-empty");
        let visibleCount = 0;

        items.forEach((item) => {
            const haystack = (
                (item.dataset.label || "") +
                " " +
                (item.textContent || "")
            ).toLowerCase();
            const isMatch = !normalized || haystack.includes(normalized);
            item.hidden = !isMatch;
            if (isMatch) visibleCount += 1;
        });

        if (emptyEl) {
            emptyEl.hidden = visibleCount > 0;
        }
    }

    function selectOrderItem(itemEl) {
        if (!itemEl) return;
        const amountCents = toCents(itemEl.dataset.amount);

        state.selectedOrder = {
            id: itemEl.dataset.id || "",
            orderNumber: itemEl.dataset.orderNumber || "",
            label: itemEl.dataset.label || "",
            amountCents: Number.isFinite(amountCents) ? amountCents : 0,
            status: (itemEl.dataset.status || "").toLowerCase(),
        };

        if (orderIdInput) orderIdInput.value = state.selectedOrder.id;
        if (orderSearch) orderSearch.value = state.selectedOrder.label;
        if (orderList) orderList.hidden = true;

        syncAmountWithMethod();
        recalculateChange();
    }

    function selectMethodItem(itemEl) {
        if (!itemEl) return;
        state.selectedMethod = (itemEl.dataset.id || "").trim().toLowerCase();

        if (methodInput) methodInput.value = state.selectedMethod;
        if (methodSearch) methodSearch.value = itemEl.dataset.label || "";
        if (methodList) methodList.hidden = true;

        updateMethodUI();
    }

    function setupSearchableDropdown(inputEl, listEl, hiddenEl, onSelect, onClear) {
        if (!inputEl || !listEl) return;

        inputEl.addEventListener("focus", () => {
            closeAllDropdowns();
            filterDropdownList(listEl, "");
            listEl.hidden = false;
        });

        inputEl.addEventListener("click", () => {
            if (listEl.hidden) {
                closeAllDropdowns();
                filterDropdownList(listEl, "");
                listEl.hidden = false;
            }
        });

        inputEl.addEventListener("input", () => {
            if (hiddenEl) hiddenEl.value = "";
            if (typeof onClear === "function") onClear();
            filterDropdownList(listEl, inputEl.value);
            listEl.hidden = false;
        });

        listEl.addEventListener("mousedown", (event) => {
            // Prevent input blur from closing the list before click registers
            const item = event.target.closest(".searchable-item");
            if (!item) return;
            event.preventDefault();
            onSelect(item);
        });
    }

    setupSearchableDropdown(
        orderSearch,
        orderList,
        orderIdInput,
        selectOrderItem,
        () => {
            state.selectedOrder = null;
            recalculateChange();
        }
    );

    setupSearchableDropdown(
        methodSearch,
        methodList,
        methodInput,
        selectMethodItem,
        () => {
            state.selectedMethod = "";
            updateMethodUI();
        }
    );

    document.addEventListener("click", (event) => {
        if (!event.target.closest(".searchable-wrapper")) {
            closeAllDropdowns();
        }
    });

    // ========================================================================
    // 3. DYNAMIC METHOD UI & LIVE CENT-EXACT CHANGE CALCULATOR
    // ========================================================================

    function syncAmountWithMethod() {
        if (!amountTenderedInput) return;
        const hasOrder = Boolean(state.selectedOrder);

        if (state.selectedMethod === "gcash_xendit" || state.selectedMethod === "gcash") {
            amountTenderedInput.value = hasOrder
                ? formatPlainDecimalFromCents(state.selectedOrder.amountCents)
                : "";
            amountTenderedInput.readOnly = true;
            amountTenderedInput.classList.add("input-readonly");
        } else {
            amountTenderedInput.readOnly = false;
            amountTenderedInput.classList.remove("input-readonly");
            // Convenience: pre-fill exact order amount when selecting an order in Cash mode if empty
            if (hasOrder && !amountTenderedInput.value.trim()) {
                amountTenderedInput.value = formatPlainDecimalFromCents(
                    state.selectedOrder.amountCents
                );
            }
        }
    }

    function recalculateChange() {
        if (!changeDisplay) return;

        if (!state.selectedOrder) {
            changeDisplay.value = "₱0.00";
            changeDisplay.style.color = "";
            return;
        }

        if (state.selectedMethod === "gcash_xendit" || state.selectedMethod === "gcash") {
            changeDisplay.value = "₱0.00";
            changeDisplay.style.color = "";
            return;
        }

        const tenderedCents = toCents(amountTenderedInput ? amountTenderedInput.value : "");
        if (!Number.isFinite(tenderedCents)) {
            changeDisplay.value = "₱0.00";
            changeDisplay.style.color = "";
            return;
        }

        const diffCents = tenderedCents - state.selectedOrder.amountCents;
        if (diffCents < 0) {
            changeDisplay.value = `Short by ${formatPesoFromCents(Math.abs(diffCents))}`;
            changeDisplay.style.color = "#dc2626";
        } else {
            changeDisplay.value = formatPesoFromCents(diffCents);
            changeDisplay.style.color = "";
        }
    }

    function updateMethodUI() {
        const method = state.selectedMethod;

        if (xenditInfoPanel) xenditInfoPanel.hidden = method !== "gcash_xendit";
        if (gcashQrPanel) gcashQrPanel.hidden = method !== "gcash";

        if (refInput) {
            if (method === "gcash") {
                refInput.disabled = false;
                refInput.required = true;
                refInput.placeholder = "Enter GCash reference number...";
                if (refHint) refHint.textContent = "Required for Manual GCash";
            } else if (method === "gcash_xendit") {
                refInput.value = "";
                refInput.disabled = true;
                refInput.required = false;
                refInput.placeholder = "Auto-generated by Xendit";
                if (refHint) refHint.textContent = "Automatic via Xendit";
            } else if (method === "cash") {
                refInput.value = "";
                refInput.disabled = true;
                refInput.required = false;
                refInput.placeholder = "Not required for Cash";
                if (refHint) refHint.textContent = "Not required for Cash";
            } else {
                refInput.disabled = false;
                refInput.required = false;
                refInput.placeholder = "Select payment method first";
                if (refHint) refHint.textContent = "Required for Manual GCash";
            }
        }

        if (paymentBtn) {
            if (method === "gcash_xendit") {
                paymentBtn.textContent = "Proceed to GCash Checkout";
            } else if (method === "gcash") {
                paymentBtn.textContent = "Confirm Manual GCash Payment";
            } else if (method === "cash") {
                paymentBtn.textContent = "Confirm Cash Payment";
            } else {
                paymentBtn.textContent = "Confirm Payment";
            }
        }

        syncAmountWithMethod();
        recalculateChange();
    }

    if (amountTenderedInput) {
        amountTenderedInput.addEventListener("input", () => {
            // Allow digits and at most one decimal point with up to 2 decimal places
            let val = amountTenderedInput.value.replace(/[^0-9.]/g, "");
            const firstDot = val.indexOf(".");
            if (firstDot !== -1) {
                val =
                    val.slice(0, firstDot + 1) +
                    val.slice(firstDot + 1).replace(/\./g, "").slice(0, 2);
            }
            if (amountTenderedInput.value !== val) {
                amountTenderedInput.value = val;
            }
            recalculateChange();
        });
    }

    // ========================================================================
    // 4. FORM SUBMISSION & LIVE XENDIT GCASH CHECKOUT FLOW
    // ========================================================================

    function setXenditStatus(message, tone = "neutral") {
        if (!xenditStatusMsg) return;
        xenditStatusMsg.textContent = message;
        if (tone === "error") {
            xenditStatusMsg.style.color = "#dc2626";
        } else if (tone === "success") {
            xenditStatusMsg.style.color = "#059669";
        } else {
            xenditStatusMsg.style.color = "";
        }
    }

    async function openXenditModal(sessionData) {
        state.xenditSession = sessionData;

        if (xenditOrderNum) xenditOrderNum.textContent = sessionData.orderNumber || "—";
        if (xenditCustomer) xenditCustomer.textContent = sessionData.customerName || "—";
        if (xenditInvoiceId) xenditInvoiceId.textContent = sessionData.invoiceId || "—";
        if (xenditAmount) xenditAmount.textContent = sessionData.amountFormatted || "₱0.00";
        if (xenditOpenLinkBtn) xenditOpenLinkBtn.href = sessionData.invoiceUrl || "#";

        setXenditStatus(
            "Complete payment on the Xendit GCash page or scan the QR code, then click Verify & Confirm.",
            "neutral"
        );

        if (verifyXenditBtn) {
            verifyXenditBtn.disabled = false;
            verifyXenditBtn.textContent = "Verify & Confirm";
        }

        if (xenditModal) xenditModal.hidden = false;
        await renderQrToCanvas(xenditQrCanvas, sessionData.invoiceUrl, 148);
    }

    function closeXenditModal() {
        if (xenditModal) xenditModal.hidden = true;
    }

    async function startXenditCheckout() {
        const createUrl = paymentForm.dataset.xenditCreateUrl;
        if (!createUrl) {
            window.alert("Xendit checkout route is not configured.");
            return;
        }

        state.isSubmitting = true;
        if (paymentBtn) {
            paymentBtn.disabled = true;
            paymentBtn.textContent = "Creating GCash Checkout...";
        }

        try {
            const response = await fetch(createUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                    Accept: "application/json",
                },
                body: JSON.stringify({
                    order_id: Number(state.selectedOrder.id),
                }),
            });

            const data = await response.json().catch(() => ({}));
            if (!response.ok || !data.ok) {
                throw new Error(
                    data.message || "Could not create Xendit GCash checkout session."
                );
            }

            await openXenditModal({
                orderId: data.order_id,
                orderNumber: data.order_number,
                customerName: data.customer_name,
                amountFormatted: data.amount_formatted,
                invoiceId: data.invoice_id,
                invoiceUrl: data.invoice_url,
            });
        } catch (err) {
            window.alert(
                err.message || "Failed to connect to Xendit. Please retry or use Manual GCash."
            );
        } finally {
            state.isSubmitting = false;
            if (paymentBtn) {
                paymentBtn.disabled = false;
                updateMethodUI();
            }
        }
    }

    async function verifyActiveXenditPayment() {
        if (!state.xenditSession) return;
        const verifyUrl = paymentForm.dataset.xenditVerifyUrl;
        if (!verifyUrl) return;

        if (verifyXenditBtn) {
            verifyXenditBtn.disabled = true;
            verifyXenditBtn.textContent = "Verifying with Xendit...";
        }
        setXenditStatus("Checking live payment status with Xendit servers...", "neutral");

        try {
            const response = await fetch(verifyUrl, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                    Accept: "application/json",
                },
                body: JSON.stringify({
                    order_id: state.xenditSession.orderId,
                    invoice_id: state.xenditSession.invoiceId,
                }),
            });

            const data = await response.json().catch(() => ({}));

            if (data.paid) {
                setXenditStatus(
                    data.message || "GCash payment verified! Reloading dashboard...",
                    "success"
                );
                if (verifyXenditBtn) verifyXenditBtn.textContent = "Payment Confirmed!";
                window.location.href = data.redirect_url || window.location.pathname;
                return;
            }

            setXenditStatus(
                data.message ||
                    "Payment is still pending. Please finish paying on Xendit, then verify again.",
                "error"
            );
            if (verifyXenditBtn) {
                verifyXenditBtn.disabled = false;
                verifyXenditBtn.textContent = "Verify & Confirm";
            }
        } catch (err) {
            setXenditStatus(
                "Could not reach the server to verify payment. Please try again.",
                "error"
            );
            if (verifyXenditBtn) {
                verifyXenditBtn.disabled = false;
                verifyXenditBtn.textContent = "Verify & Confirm";
            }
        }
    }

    paymentForm.addEventListener("submit", (event) => {
        if (state.isSubmitting) {
            event.preventDefault();
            return;
        }

        if (!state.selectedOrder || !orderIdInput || !orderIdInput.value) {
            event.preventDefault();
            window.alert("Please select an unpaid order from the list.");
            if (orderSearch) orderSearch.focus();
            return;
        }

        if (!state.selectedMethod || !methodInput || !methodInput.value) {
            event.preventDefault();
            window.alert("Please select a payment method.");
            if (methodSearch) methodSearch.focus();
            return;
        }

        // Branch A: Automated Xendit GCash Checkout (AJAX + Modal)
        if (state.selectedMethod === "gcash_xendit") {
            event.preventDefault();
            startXenditCheckout();
            return;
        }

        // Branch B: Manual Cash or Manual GCash (Standard Form POST)
        const tenderedCents = toCents(amountTenderedInput ? amountTenderedInput.value : "");
        if (!Number.isFinite(tenderedCents) || tenderedCents < state.selectedOrder.amountCents) {
            event.preventDefault();
            window.alert(
                `Amount received must be at least ${formatPesoFromCents(
                    state.selectedOrder.amountCents
                )}.`
            );
            if (amountTenderedInput) amountTenderedInput.focus();
            return;
        }

        if (state.selectedMethod === "gcash" && refInput && !refInput.value.trim()) {
            event.preventDefault();
            window.alert("Please enter the GCash reference number.");
            refInput.focus();
            return;
        }

        state.isSubmitting = true;
        if (paymentBtn) {
            paymentBtn.disabled = true;
            paymentBtn.textContent = "Processing...";
        }
    });

    if (verifyXenditBtn) {
        verifyXenditBtn.addEventListener("click", verifyActiveXenditPayment);
    }
    if (closeXenditModalBtn) {
        closeXenditModalBtn.addEventListener("click", closeXenditModal);
    }
    if (xenditModal) {
        xenditModal.addEventListener("click", (event) => {
            if (event.target === xenditModal) closeXenditModal();
        });
    }

    // ========================================================================
    // 5. OFFICIAL E-RECEIPT MODAL (Itemized Services + Hybrid QR + Print)
    // ========================================================================

    function buildOfflineReceiptText(data) {
        const lines = [
            "BM'S LAUNDRY SHOP - OFFICIAL RECEIPT",
            `Receipt: ${data.receiptId}`,
            `Order: ${data.orderNum}`,
            `Date: ${data.date}`,
            `Customer: ${data.customer}`,
            `Method: ${data.methodDisplay}`,
            `Ref: ${data.ref}`,
            `Total Paid: ${data.amount}`,
            `Status: ${data.status}`,
        ];
        return lines.join("\n");
    }

    function getActiveReceiptQrPayload() {
        if (!state.receiptData) return "";
        if (state.receiptQrMode === "web" && state.receiptData.receiptUrl) {
            return state.receiptData.receiptUrl;
        }
        return buildOfflineReceiptText(state.receiptData);
    }

    async function updateReceiptQrDisplay() {
        if (!state.receiptData) return;

        const isWeb = state.receiptQrMode === "web" && Boolean(state.receiptData.receiptUrl);
        state.receiptQrMode = isWeb ? "web" : "offline";

        if (qrModeWebBtn) {
            qrModeWebBtn.classList.toggle("is-active", isWeb);
            qrModeWebBtn.setAttribute("aria-pressed", String(isWeb));
            qrModeWebBtn.disabled = !state.receiptData.receiptUrl;
        }
        if (qrModeOfflineBtn) {
            qrModeOfflineBtn.classList.toggle("is-active", !isWeb);
            qrModeOfflineBtn.setAttribute("aria-pressed", String(!isWeb));
        }
        if (rcptQrModeNote) {
            rcptQrModeNote.textContent = isWeb
                ? "Scan to open the verified mobile E-Receipt page."
                : "Offline text receipt — works even without internet access.";
        }

        await renderQrToCanvas(rcptQrCanvas, getActiveReceiptQrPayload(), 148);
    }

    function renderReceiptItems(items) {
        if (!rcptItemsList) return;
        rcptItemsList.innerHTML = "";

        const safeItems = Array.isArray(items) && items.length ? items : [];
        safeItems.forEach((it) => {
            const row = document.createElement("div");
            row.className = "receipt-item-row";

            const meta = document.createElement("div");
            meta.className = "receipt-item-meta";

            const nameEl = document.createElement("strong");
            nameEl.textContent = it.service_name || "Laundry Service";

            const detailEl = document.createElement("span");
            const qty = it.quantity || "1";
            const unit = it.unit_label || "kg";
            const rateCents = toCents(it.rate);
            const rateText = Number.isFinite(rateCents)
                ? formatPesoFromCents(rateCents)
                : `₱${it.rate || "0.00"}`;
            detailEl.textContent = `${qty} ${unit} × ${rateText}`;

            meta.appendChild(nameEl);
            meta.appendChild(detailEl);

            const subEl = document.createElement("strong");
            subEl.className = "receipt-item-sub";
            const subCents = toCents(it.subtotal);
            subEl.textContent = Number.isFinite(subCents)
                ? formatPesoFromCents(subCents)
                : `₱${it.subtotal || "0.00"}`;

            row.appendChild(meta);
            row.appendChild(subEl);
            rcptItemsList.appendChild(row);
        });
    }

    async function openReceiptModal(btn) {
        let parsedItems = [];
        try {
            parsedItems = JSON.parse(btn.dataset.items || "[]");
        } catch {
            parsedItems = [];
        }

        const rawMethod = (btn.dataset.method || "CASH").toUpperCase();
        const rawProvider = (btn.dataset.provider || "MANUAL").toUpperCase();
        const methodDisplay =
            rawMethod === "GCASH" && rawProvider === "XENDIT"
                ? "GCASH (XENDIT)"
                : rawMethod;

        state.receiptData = {
            receiptId: btn.dataset.receiptId || "—",
            orderNum: btn.dataset.orderNum || "—",
            customer: btn.dataset.customer || "—",
            phone: btn.dataset.phone || "—",
            amount: btn.dataset.amount || "₱0.00",
            methodDisplay,
            ref: btn.dataset.ref || "N/A",
            status: btn.dataset.status || "PAID",
            cashier: btn.dataset.cashier || "Staff",
            date: btn.dataset.date || "N/A",
            items: parsedItems,
            receiptUrl: (btn.dataset.receiptUrl || "").trim(),
        };

        if (rcptId) rcptId.textContent = state.receiptData.receiptId;
        if (rcptOrderNum) rcptOrderNum.textContent = state.receiptData.orderNum;
        if (rcptDate) rcptDate.textContent = state.receiptData.date;
        if (rcptCustomer) rcptCustomer.textContent = state.receiptData.customer;
        if (rcptPhone) rcptPhone.textContent = state.receiptData.phone;
        if (rcptMethod) rcptMethod.textContent = state.receiptData.methodDisplay;
        if (rcptRef) rcptRef.textContent = state.receiptData.ref;
        if (rcptCashier) rcptCashier.textContent = state.receiptData.cashier;
        if (rcptAmount) rcptAmount.textContent = state.receiptData.amount;

        renderReceiptItems(state.receiptData.items);

        state.receiptQrMode = state.receiptData.receiptUrl ? "web" : "offline";
        if (receiptModal) receiptModal.hidden = false;
        await updateReceiptQrDisplay();
    }

    function closeReceiptModal() {
        if (receiptModal) receiptModal.hidden = true;
    }

    function printActiveReceipt() {
        if (!state.receiptData) return;
        const d = state.receiptData;

        let qrDataUrl = "";
        try {
            if (rcptQrCanvas) qrDataUrl = rcptQrCanvas.toDataURL("image/png");
        } catch {
            qrDataUrl = "";
        }

        const itemRowsHtml = (d.items || [])
            .map((it) => {
                const subCents = toCents(it.subtotal);
                const subText = Number.isFinite(subCents)
                    ? formatPesoFromCents(subCents)
                    : `₱${it.subtotal || "0.00"}`;
                return `
                    <tr>
                        <td>
                            <strong>${escapeHtml(it.service_name || "Laundry Service")}</strong><br>
                            <small>${escapeHtml(it.quantity || "1")} ${escapeHtml(it.unit_label || "kg")}</small>
                        </td>
                        <td style="text-align:right;white-space:nowrap;">${escapeHtml(subText)}</td>
                    </tr>
                `;
            })
            .join("");

        const printWin = window.open("", "_blank", "width=420,height=680");
        if (!printWin) {
            window.print();
            return;
        }

        printWin.document.open();
        printWin.document.write(`<!doctype html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <title>Receipt ${escapeHtml(d.receiptId)}</title>
    <style>
        body { font-family: "Segoe UI", Arial, sans-serif; color: #0f172a; margin: 20px; font-size: 13px; }
        .sheet { max-width: 340px; margin: 0 auto; }
        .center { text-align: center; }
        .brand { font-size: 17px; font-weight: 700; margin-bottom: 2px; }
        .sub { color: #475569; font-size: 11px; margin-bottom: 12px; }
        hr { border: none; border-top: 1px dashed #94a3b8; margin: 10px 0; }
        table { width: 100%; border-collapse: collapse; }
        td { padding: 3px 0; vertical-align: top; }
        .lbl { color: #475569; }
        .val { text-align: right; font-weight: 600; }
        .total-row td { font-size: 15px; font-weight: 700; padding-top: 8px; }
        .qr-wrap { text-align: center; margin-top: 14px; }
        .qr-wrap img { width: 132px; height: 132px; }
        .foot { text-align: center; font-size: 11px; color: #475569; margin-top: 10px; }
    </style>
</head>
<body>
    <div class="sheet">
        <div class="center">
            <div class="brand">BM's Laundry Shop</div>
            <div class="sub">Official Digital Payment Receipt &bull; WashWise</div>
        </div>
        <hr>
        <table>
            <tr><td class="lbl">Receipt No.</td><td class="val">${escapeHtml(d.receiptId)}</td></tr>
            <tr><td class="lbl">Order No.</td><td class="val">${escapeHtml(d.orderNum)}</td></tr>
            <tr><td class="lbl">Date Paid</td><td class="val">${escapeHtml(d.date)}</td></tr>
            <tr><td class="lbl">Customer</td><td class="val">${escapeHtml(d.customer)}</td></tr>
            <tr><td class="lbl">Method</td><td class="val">${escapeHtml(d.methodDisplay)}</td></tr>
            <tr><td class="lbl">Reference</td><td class="val">${escapeHtml(d.ref)}</td></tr>
            <tr><td class="lbl">Cashier</td><td class="val">${escapeHtml(d.cashier)}</td></tr>
        </table>
        <hr>
        <table>
            ${itemRowsHtml}
            <tr class="total-row">
                <td>TOTAL PAID</td>
                <td style="text-align:right;">${escapeHtml(d.amount)}</td>
            </tr>
        </table>
        ${qrDataUrl ? `<div class="qr-wrap"><img src="${qrDataUrl}" alt="Verification QR"></div>` : ""}
        <div class="foot">Thank you for trusting BM's Laundry Shop!</div>
    </div>
    <script>window.onload = function() { window.print(); };</script>
</body>
</html>`);
        printWin.document.close();
    }

    document.addEventListener("click", (event) => {
        const btn = event.target.closest(".view-receipt-btn");
        if (btn) {
            openReceiptModal(btn);
        }
    });

    if (qrModeWebBtn) {
        qrModeWebBtn.addEventListener("click", () => {
            state.receiptQrMode = "web";
            updateReceiptQrDisplay();
        });
    }
    if (qrModeOfflineBtn) {
        qrModeOfflineBtn.addEventListener("click", () => {
            state.receiptQrMode = "offline";
            updateReceiptQrDisplay();
        });
    }
    if (printReceiptBtn) {
        printReceiptBtn.addEventListener("click", printActiveReceipt);
    }
    if (closeReceiptModalBtn) {
        closeReceiptModalBtn.addEventListener("click", closeReceiptModal);
    }
    if (receiptModal) {
        receiptModal.addEventListener("click", (event) => {
            if (event.target === receiptModal) closeReceiptModal();
        });
    }

    // ========================================================================
    // 6. REUSABLE QR ZOOM MODAL (Shop GCash QR, Xendit QR & E-Receipt QR)
    // ========================================================================

    function openQrZoomImage(title, imgSrc, caption) {
        if (!qrZoomModal || !imgSrc) return;
        if (qrZoomTitle) qrZoomTitle.textContent = title;
        if (qrZoomCaption) qrZoomCaption.textContent = caption || "";
        if (qrZoomCanvas) qrZoomCanvas.hidden = true;
        if (qrZoomImg) {
            qrZoomImg.src = imgSrc;
            qrZoomImg.hidden = false;
        }
        qrZoomModal.hidden = false;
    }

    async function openQrZoomCanvas(title, qrText, caption) {
        if (!qrZoomModal || !qrText) return;
        if (qrZoomTitle) qrZoomTitle.textContent = title;
        if (qrZoomCaption) qrZoomCaption.textContent = caption || "";
        if (qrZoomImg) {
            qrZoomImg.hidden = true;
            qrZoomImg.removeAttribute("src");
        }
        if (qrZoomCanvas) qrZoomCanvas.hidden = false;
        qrZoomModal.hidden = false;
        await renderQrToCanvas(qrZoomCanvas, qrText, 260);
    }

    function closeQrZoomModal() {
        if (qrZoomModal) qrZoomModal.hidden = true;
    }

    if (shopGcashQrBtn) {
        shopGcashQrBtn.addEventListener("click", () => {
            openQrZoomImage(
                "Shop GCash QR Code",
                shopGcashQrBtn.dataset.qrSrc || "",
                "Scan using GCash app, then enter the reference number on the form."
            );
        });
    }

    if (xenditQrTrigger) {
        xenditQrTrigger.addEventListener("click", () => {
            if (!state.xenditSession || !state.xenditSession.invoiceUrl) return;
            openQrZoomCanvas(
                `GCash Checkout — ${state.xenditSession.orderNumber}`,
                state.xenditSession.invoiceUrl,
                `Amount Due: ${state.xenditSession.amountFormatted} (Powered by Xendit)`
            );
        });
    }

    if (receiptQrTrigger) {
        receiptQrTrigger.addEventListener("click", () => {
            if (!state.receiptData) return;
            const label =
                state.receiptQrMode === "web"
                    ? "Scan to open the verified online E-Receipt."
                    : "Offline text verification QR code.";
            openQrZoomCanvas(
                `E-Receipt QR — ${state.receiptData.orderNum}`,
                getActiveReceiptQrPayload(),
                label
            );
        });
    }

    if (closeQrZoomModalBtn) {
        closeQrZoomModalBtn.addEventListener("click", closeQrZoomModal);
    }
    if (qrZoomModal) {
        qrZoomModal.addEventListener("click", (event) => {
            if (event.target === qrZoomModal) closeQrZoomModal();
        });
    }

    // Layered Escape key handling: closes top-most modal first
    document.addEventListener("keydown", (event) => {
        if (event.key !== "Escape") return;
        if (qrZoomModal && !qrZoomModal.hidden) {
            closeQrZoomModal();
        } else if (xenditModal && !xenditModal.hidden) {
            closeXenditModal();
        } else if (receiptModal && !receiptModal.hidden) {
            closeReceiptModal();
        } else {
            closeAllDropdowns();
        }
    });

    // ========================================================================
    // 7. INITIALIZATION (Pre-select Order if Returned From Failed Checkout)
    // ========================================================================

    const urlParams = new URLSearchParams(window.location.search);
    const preselectOrderId = urlParams.get("order_id");
    if (preselectOrderId && orderList) {
        const match = orderList.querySelector(
            `.searchable-item[data-id="${CSS.escape(preselectOrderId)}"]`
        );
        if (match) {
            selectOrderItem(match);
        }
    }

    updateMethodUI();
})();