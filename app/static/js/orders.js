/*
SCRIPT: app/static/js/orders.js
DESCRIPTION: Handle client-side behavior for the orders interface, including
             live shop-wide & per-service dynamic pricing rules, searchable
             dropdowns, locked-customer multi-service cart, custom frosted
             status dropdown, and AJAX-powered Owner Override RBAC.
*/

(() => {
    "use strict";

    // Configuration constants
    const MAX_ORDER_QTY = 500;
    const MAX_ITEMS_PER_ORDER = 20;
    const MIN_CANCEL_REASON_LEN = 3;
    const MAX_CANCEL_REASON_LEN = 250;
    const WHOLE_UNIT_TYPES = new Set(["per_piece", "fixed"]);
    const CANCEL_STATUSES = new Set(["cancelled", "voided"]);

    /**
     * Formats a Peso value with thousand separators and 2 decimal places.
     */
    function formatPesoAmount(value) {
        return Number(value || 0).toLocaleString("en-PH", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    }

    /**
     * Rounds a numeric value to 2 decimal places (centavo precision) to mirror
     * backend Python Decimal ROUND_HALF_UP calculations.
     */
    function roundCentavos(value) {
        return Math.round((Number(value || 0) + Number.EPSILON) * 100) / 100;
    }

    /**
     * Formats a quantity by removing unnecessary trailing zeroes (e.g., 2.00 -> "2").
     */
    function formatQuantity(value) {
        const rounded = roundCentavos(value);
        if (!Number.isFinite(rounded) || rounded <= 0) return "0";
        return String(rounded);
    }

    /**
     * Locks a button during form submission to prevent duplicate requests.
     */
    function lockSubmitButton(btn, busyText) {
        if (!btn) return;
        btn.disabled = true;
        btn.classList.add("is-busy");
        if (busyText) btn.textContent = busyText;
    }

    /**
     * Restores a locked submit button after an inline AJAX validation error.
     */
    function unlockSubmitButton(btn, labelText) {
        if (!btn) return;
        btn.disabled = false;
        btn.classList.remove("is-busy");
        if (labelText) btn.textContent = labelText;
    }

    /**
     * Sanitizes manual quantity text based on whether whole numbers are required.
     * - Whole unit (per_piece / fixed): preserve decimal marks for validation.
     * - Decimal unit (per_kg): digits + at most one dot + up to 2 decimal places.
     */
    function sanitizeQuantityText(rawValue, requireWhole) {
        const str = String(rawValue || "");
        if (requireWhole) {
            return str.replace(/[^0-9.]/g, "");
        }

        const cleaned = str.replace(/[^0-9.]/g, "");
        const dotIndex = cleaned.indexOf(".");
        if (dotIndex === -1) return cleaned;

        const intPart = cleaned.slice(0, dotIndex);
        const decPart = cleaned
            .slice(dotIndex + 1)
            .replace(/\./g, "")
            .slice(0, 2);
        return `${intPart}.${decPart}`;
    }

    /**
     * Resolves the rate suffix consistently with orders.html dropdown labels.
     */
    function formatRateSuffix(serviceType, unitLabel) {
        const cleanUnit = (unitLabel || "").trim();
        if (serviceType === "fixed" && (!cleanUnit || cleanUnit.toLowerCase() === "fixed")) {
            return "fixed";
        }
        return `/ ${cleanUnit || "kg"}`;
    }

    /**
     * Reads live shop-wide dynamic pricing rules injected onto #newOrderForm by
     * Flask, falling back safely to the standard ₱180.00 rule if absent.
     */
    function readDynamicPricingConfig(formEl) {
        const hasAttr = Boolean(
            formEl && formEl.dataset && formEl.dataset.minCharge !== undefined
        );
        if (!hasAttr) {
            return {
                amount: 180,
                enabled: true,
                eligibleTypes: new Set(["per_kg", "per_piece"]),
            };
        }

        const parsedAmount = parseFloat(formEl.dataset.minCharge);
        const amount =
            Number.isFinite(parsedAmount) && parsedAmount >= 0
                ? roundCentavos(parsedAmount)
                : 0;
        const eligibleTypes = new Set(
            (formEl.dataset.minChargeTypes || "")
                .split(",")
                .map((s) => s.trim().toLowerCase())
                .filter(Boolean)
        );
        const enabled =
            formEl.dataset.minChargeEnabled === "1" &&
            amount > 0 &&
            eligibleTypes.size > 0;

        return { amount, enabled, eligibleTypes };
    }

    /**
     * Resolves a single service's effective minimum-charge rule from its
     * dropdown item data-* attributes, falling back to shopPricingConfig.
     */
    function resolveItemMinRule(selectedItem, shopPricingConfig) {
        const hasPerServiceAttr = Boolean(
            selectedItem &&
            selectedItem.dataset &&
            selectedItem.dataset.minEnabled !== undefined
        );

        if (hasPerServiceAttr) {
            const parsedMin = parseFloat(selectedItem.dataset.minCharge);
            const minCharge =
                Number.isFinite(parsedMin) && parsedMin > 0
                    ? roundCentavos(parsedMin)
                    : 0;
            const minEnabled =
                selectedItem.dataset.minEnabled === "1" && minCharge > 0;
            const minMode = (selectedItem.dataset.minMode || "default").toLowerCase();

            return { minEnabled, minCharge, minMode };
        }

        // Safe fallback to shop-wide Settings rule if per-service attributes are absent
        const svcType = (
            (selectedItem && selectedItem.dataset && selectedItem.dataset.type) ||
            "per_kg"
        ).toLowerCase();
        const fallbackEnabled =
            shopPricingConfig.enabled && shopPricingConfig.eligibleTypes.has(svcType);

        return {
            minEnabled: fallbackEnabled,
            minCharge: fallbackEnabled ? shopPricingConfig.amount : 0,
            minMode: "default",
        };
    }

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        const openDropdownClosers = [];

        function closeOtherDropdowns(exceptCloser) {
            openDropdownClosers.forEach((closer) => {
                if (closer !== exceptCloser) closer();
            });
        }

        // =====================================================================
        // 1. SEARCHABLE DROPDOWN WIDGET (Lock-aware & Exact-match safe)
        // =====================================================================
        function setupSearchableDropdown(inputId, listId, hiddenId, callbacks = {}) {
            const input = $(inputId);
            const list = $(listId);
            const hiddenInput = $(hiddenId);
            if (!input || !list || !hiddenInput) return null;

            const items = Array.from(list.querySelectorAll(".searchable-item"));
            const emptyMsg = list.querySelector(".searchable-empty");
            let isLocked = false;

            const closeList = () => {
                list.hidden = true;
            };
            openDropdownClosers.push(closeList);

            function filterItems(rawQuery) {
                const query = (rawQuery || "").trim().toLowerCase();
                let matches = 0;

                items.forEach((item) => {
                    const isMatch = !query || item.textContent.toLowerCase().includes(query);
                    item.style.display = isMatch ? "flex" : "none";
                    if (isMatch) matches++;
                });

                if (emptyMsg) emptyMsg.hidden = matches > 0;
            }

            function markSelected(activeItem) {
                items.forEach((it) => it.classList.toggle("is-selected", it === activeItem));
            }

            function selectItem(item) {
                if (!item || isLocked) return false;
                input.value = item.dataset.name || "";
                hiddenInput.value = item.dataset.id || "";
                input.setCustomValidity("");
                markSelected(item);
                list.hidden = true;
                if (typeof callbacks.onSelect === "function") callbacks.onSelect(item);
                return true;
            }

            function resolveExactMatch() {
                if (hiddenInput.value) return true;
                const typed = input.value.trim().toLowerCase();
                if (!typed) return false;

                const exact = items.find((item) => {
                    const nameMatch = (item.dataset.name || "").trim().toLowerCase() === typed;
                    const subEl = item.querySelector("span");
                    const subMatch = subEl && subEl.textContent.trim().toLowerCase() === typed;
                    return nameMatch || subMatch;
                });

                if (exact) return selectItem(exact);
                return false;
            }

            function setLocked(shouldLock) {
                isLocked = Boolean(shouldLock);
                input.readOnly = isLocked;
                input.classList.toggle("input-readonly", isLocked);
                input.setAttribute("aria-readonly", isLocked ? "true" : "false");
                if (isLocked) {
                    list.hidden = true;
                    input.setCustomValidity("");
                }
            }

            input.addEventListener("focus", () => {
                if (isLocked) {
                    list.hidden = true;
                    return;
                }
                closeOtherDropdowns(closeList);
                filterItems(hiddenInput.value ? "" : input.value);
                list.hidden = false;
            });

            // Re-open the dropdown even when the input is already focused
            input.addEventListener("click", () => {
                if (isLocked) {
                    list.hidden = true;
                    return;
                }
                if (list.hidden) {
                    closeOtherDropdowns(closeList);
                    filterItems(hiddenInput.value ? "" : input.value);
                    list.hidden = false;
                }
            });

            input.addEventListener("input", () => {
                if (isLocked) return;

                if (hiddenInput.value) {
                    hiddenInput.value = "";
                    markSelected(null);
                    if (typeof callbacks.onClear === "function") callbacks.onClear();
                }
                input.setCustomValidity("");
                closeOtherDropdowns(closeList);
                filterItems(input.value);
                list.hidden = false;
            });

            items.forEach((item) => {
                item.addEventListener("click", () => selectItem(item));
            });

            document.addEventListener("click", (e) => {
                if (isLocked) {
                    list.hidden = true;
                    return;
                }
                if (!input.contains(e.target) && !list.contains(e.target)) {
                    list.hidden = true;
                    if (!hiddenInput.value && input.value.trim()) {
                        if (!resolveExactMatch()) input.value = "";
                    }
                }
            });

            const clearSelection = () => {
                if (isLocked) return;
                input.value = "";
                hiddenInput.value = "";
                input.setCustomValidity("");
                markSelected(null);
                list.hidden = true;
            };

            return {
                input,
                list,
                hiddenInput,
                closeList,
                clearSelection,
                resolveExactMatch,
                setLocked,
            };
        }

        // =====================================================================
        // 2. CUSTOMER LOCK, SERVICE, TYPE-AWARE QUANTITY & MULTI-SERVICE CART
        // =====================================================================
        const newOrderForm = $("newOrderForm");
        const pricingConfig = readDynamicPricingConfig(newOrderForm);

        const customerLockBadge = $("customerLockBadge");
        const customerDropdown = setupSearchableDropdown(
            "customer_search",
            "customer_list",
            "customer_id"
        );

        let draftService = null;
        let cartItems = [];

        const weightInput = $("weight_kg");
        const weightUnitAffix = $("weightUnitAffix");
        const weightModeHint = $("weightModeHint");
        const totalInput = $("total_amount");

        const summaryItemCount = $("summaryItemCount");
        const summaryService = $("summaryService");
        const summaryRate = $("summaryRate");
        const summaryWeight = $("summaryWeight");
        const summaryMinChargeNote = $("summaryMinChargeNote");

        const addItemBtn = $("addServiceItemBtn");
        const cartCountEl = $("orderCartCount");
        const cartEmptyEl = $("orderCartEmpty");
        const cartListEl = $("orderCartList");
        const clearCartBtn = $("clearCartBtn");
        const orderItemsJsonInput = $("orderItemsJson");

        function isWholeUnitType(serviceType) {
            return WHOLE_UNIT_TYPES.has((serviceType || "per_kg").toLowerCase());
        }

        /**
         * Returns the active minimum charge floor for a specific cart/draft item
         * (0 if the service is exempt or shop minimum charge is disabled).
         */
        function getItemMinCharge(item) {
            if (!item) return 0;
            if (typeof item.minEnabled === "boolean") {
                return item.minEnabled && item.minCharge > 0 ? item.minCharge : 0;
            }

            // Fallback to shop-wide Settings rule
            const eligible =
                pricingConfig.enabled &&
                pricingConfig.eligibleTypes.has((item.type || "").toLowerCase());
            return eligible ? pricingConfig.amount : 0;
        }

        function itemSubtotal(item) {
            const rawSubtotal = roundCentavos(item.price * item.quantity);
            const minCharge = getItemMinCharge(item);
            return minCharge > 0 ? Math.max(minCharge, rawSubtotal) : rawSubtotal;
        }

        function itemHasMinimumCharge(item) {
            const minCharge = getItemMinCharge(item);
            if (minCharge <= 0) return false;
            const rawSubtotal = roundCentavos(item.price * item.quantity);
            return rawSubtotal < minCharge;
        }

        /**
         * Locks the selected Customer while the cart has items to prevent mixing customers.
         */
        function syncCustomerLock() {
            const shouldLock = cartItems.length > 0;
            if (customerDropdown) customerDropdown.setLocked(shouldLock);
            if (customerLockBadge) customerLockBadge.hidden = !shouldLock;
        }

        function ensureValidCustomerSelected(validationMessage) {
            if (!customerDropdown) return true;

            if (!customerDropdown.hiddenInput.value) customerDropdown.resolveExactMatch();

            if (!customerDropdown.hiddenInput.value) {
                customerDropdown.input.setCustomValidity(
                    validationMessage || "Please select a customer."
                );
                customerDropdown.input.reportValidity();
                customerDropdown.input.focus();
                return false;
            }
            customerDropdown.input.setCustomValidity("");
            return true;
        }

        function parseDraftQuantity(requireWhole) {
            if (!weightInput) return { value: null, error: "Quantity field is missing." };
            const raw = weightInput.value.trim();
            if (!raw) return { value: null, error: "Please enter a valid weight or quantity." };

            if (requireWhole && !/^\d+$/.test(raw)) {
                return {
                    value: null,
                    error: "Per-piece and fixed services require whole numbers only.",
                };
            }

            if (!requireWhole && !/^(?:\d+\.?\d*|\.\d+)$/.test(raw)) {
                return { value: null, error: "Enter a valid number (e.g., 1, 1.5)." };
            }
            if (requireWhole && raw.includes(".")) {
                return {
                    value: null,
                    error: "Per-piece and fixed services require whole numbers only (e.g., 1, 2, 3).",
                };
            }

            const parsed = roundCentavos(parseFloat(raw));
            if (!Number.isFinite(parsed) || parsed <= 0 || parsed > MAX_ORDER_QTY) {
                return {
                    value: null,
                    error: `Enter a quantity greater than 0 (max ${MAX_ORDER_QTY}).`,
                };
            }
            return { value: requireWhole ? Math.round(parsed) : parsed, error: null };
        }

        /**
         * Combines saved cart items and the currently active draft item.
         */
        function buildEffectiveItems() {
            const mergedMap = new Map();

            cartItems.forEach((item) => {
                mergedMap.set(item.service_id, { ...item });
            });

            if (draftService && weightInput && weightInput.value.trim()) {
                const { value: draftQty } = parseDraftQuantity(isWholeUnitType(draftService.type));
                if (draftQty && draftQty > 0) {
                    const existing = mergedMap.get(draftService.service_id);
                    if (existing) {
                        existing.quantity = roundCentavos(existing.quantity + draftQty);
                    } else {
                        mergedMap.set(draftService.service_id, {
                            ...draftService,
                            quantity: draftQty,
                        });
                    }
                }
            }
            return Array.from(mergedMap.values());
        }

        /**
         * Recomputes the Summary Tile totals and line breakdowns in real time.
         */
        function updateSummary() {
            const effectiveItems = buildEffectiveItems();
            let grandTotal = 0;

            effectiveItems.forEach((item) => {
                grandTotal = roundCentavos(grandTotal + itemSubtotal(item));
            });

            if (totalInput) totalInput.value = formatPesoAmount(grandTotal);
            if (summaryMinChargeNote) {
                const triggeredItems = effectiveItems.filter(itemHasMinimumCharge);
                const minApplied = triggeredItems.length > 0;
                summaryMinChargeNote.hidden = !minApplied;
                if (minApplied) {
                    const uniqueMins = Array.from(
                        new Set(triggeredItems.map((it) => getItemMinCharge(it)))
                    );
                    summaryMinChargeNote.textContent =
                        uniqueMins.length === 1
                            ? `(Min. charge ₱${formatPesoAmount(uniqueMins[0])} applied)`
                            : "(Per-service min. charges applied)";
                }
            }

            if (effectiveItems.length > 1) {
                if (summaryItemCount) summaryItemCount.textContent = `${effectiveItems.length} services`;
                if (summaryService) {
                    summaryService.textContent = `${effectiveItems[0].name} + ${effectiveItems.length - 1} more`;
                }
                if (summaryRate) summaryRate.textContent = "Itemized";
                if (summaryWeight) {
                    summaryWeight.textContent = effectiveItems
                        .map((it) => `${formatQuantity(it.quantity)} ${it.unit}`)
                        .join(" + ");
                }
                return;
            }

            if (effectiveItems.length === 1) {
                const only = effectiveItems[0];
                const unitSuffix = formatRateSuffix(only.type, only.unit);
                if (summaryItemCount) summaryItemCount.textContent = "1 service";
                if (summaryService) summaryService.textContent = only.name;
                if (summaryRate) {
                    summaryRate.textContent = `₱${formatPesoAmount(only.price)} ${unitSuffix}`;
                }
                if (summaryWeight) {
                    summaryWeight.textContent = `${formatQuantity(only.quantity)} ${only.unit}`;
                }
                return;
            }

            if (draftService) {
                const unitSuffix = formatRateSuffix(draftService.type, draftService.unit);
                if (summaryItemCount) summaryItemCount.textContent = "—";
                if (summaryService) summaryService.textContent = draftService.name;
                if (summaryRate) {
                    summaryRate.textContent = `₱${formatPesoAmount(draftService.price)} ${unitSuffix}`;
                }
                if (summaryWeight) summaryWeight.textContent = "—";
                return;
            }

            if (summaryItemCount) summaryItemCount.textContent = "—";
            if (summaryService) summaryService.textContent = "—";
            if (summaryRate) summaryRate.textContent = "—";
            if (summaryWeight) summaryWeight.textContent = "—";
        }

        /**
         * Renders the itemized queue safely via DOM APIs and syncs Customer Lock state.
         */
        function renderCart(scrollToLatest = false) {
            if (!cartListEl) return;

            cartListEl.innerHTML = "";
            if (cartCountEl) cartCountEl.textContent = String(cartItems.length);

            const hasItems = cartItems.length > 0;
            if (cartEmptyEl) cartEmptyEl.hidden = hasItems;
            if (clearCartBtn) clearCartBtn.hidden = !hasItems;
            cartListEl.hidden = !hasItems;

            if (hasItems) {
                cartItems.forEach((item, idx) => {
                    const subtotal = itemSubtotal(item);
                    const row = document.createElement("div");
                    row.className = "order-cart-item";

                    const meta = document.createElement("div");
                    meta.className = "order-cart-meta";
                    const titleEl = document.createElement("strong");
                    titleEl.textContent = item.name;
                    const subEl = document.createElement("span");
                    subEl.textContent = `${formatQuantity(item.quantity)} ${item.unit} × ₱${formatPesoAmount(item.price)}`;
                    meta.appendChild(titleEl);
                    meta.appendChild(subEl);
                    if (itemHasMinimumCharge(item)) {
                        const itemMin = getItemMinCharge(item);
                        const minimumNote = document.createElement("span");
                        minimumNote.className = "min-charge-note";
                        minimumNote.textContent = `(Min. charge ₱${formatPesoAmount(itemMin)} applied)`;
                        meta.appendChild(minimumNote);
                    }

                    const right = document.createElement("div");
                    right.className = "order-cart-right";
                    const priceEl = document.createElement("span");
                    priceEl.className = "order-cart-subtotal";
                    priceEl.textContent = `₱${formatPesoAmount(subtotal)}`;

                    const removeBtn = document.createElement("button");
                    removeBtn.type = "button";
                    removeBtn.className = "order-cart-remove";
                    removeBtn.dataset.index = String(idx);
                    removeBtn.setAttribute("aria-label", `Remove ${item.name}`);
                    removeBtn.title = "Remove service";
                    removeBtn.textContent = "×";

                    right.appendChild(priceEl);
                    right.appendChild(removeBtn);
                    row.appendChild(meta);
                    row.appendChild(right);
                    cartListEl.appendChild(row);
                });

                // Auto-scroll to show the latest added item
                if (scrollToLatest) cartListEl.scrollTop = cartListEl.scrollHeight;
            }

            syncCustomerLock();
            updateSummary();
        }

        function resetDraftService() {
            draftService = null;
            if (weightUnitAffix) weightUnitAffix.textContent = "kg / pcs";
            if (weightModeHint) weightModeHint.textContent = "decimals for kg • whole for pcs";
            if (weightInput) {
                weightInput.setAttribute("inputmode", "decimal");
                weightInput.setAttribute("step", "0.1");
                weightInput.setAttribute("min", "0.1");
                weightInput.placeholder = "0";
            }
            updateSummary();
        }

        const serviceDropdown = setupSearchableDropdown(
            "service_search",
            "service_list",
            "service_id",
            {
                onSelect: (selectedItem) => {
                    const svcType = (selectedItem.dataset.type || "per_kg").toLowerCase();
                    const wholeOnly = isWholeUnitType(svcType);
                    const minRule = resolveItemMinRule(selectedItem, pricingConfig);

                    draftService = {
                        service_id: parseInt(selectedItem.dataset.id, 10),
                        name: selectedItem.dataset.name || "",
                        price: roundCentavos(parseFloat(selectedItem.dataset.price) || 0),
                        unit: selectedItem.dataset.unit || (wholeOnly ? "piece" : "kg"),
                        type: svcType,
                        minEnabled: minRule.minEnabled,
                        minCharge: minRule.minCharge,
                        minMode: minRule.minMode,
                    };

                    if (weightUnitAffix) weightUnitAffix.textContent = draftService.unit;
                    if (weightModeHint) {
                        weightModeHint.textContent = wholeOnly
                            ? "whole numbers only (e.g., 1, 2)"
                            : "decimals allowed (e.g., 1.2, 3.5)";
                    }

                    if (weightInput) {
                        weightInput.setAttribute("inputmode", wholeOnly ? "numeric" : "decimal");
                        weightInput.setAttribute("step", wholeOnly ? "1" : "0.1");
                        weightInput.setAttribute("min", wholeOnly ? "1" : "0.1");
                        weightInput.placeholder = "0";
                        weightInput.setCustomValidity("");

                        weightInput.focus();
                    }
                    updateSummary();
                },
                onClear: resetDraftService,
            }
        );

        if (weightInput) {
            weightInput.addEventListener("input", () => {
                const wholeOnly = draftService ? isWholeUnitType(draftService.type) : false;
                const sanitized = sanitizeQuantityText(weightInput.value, wholeOnly);
                if (sanitized !== weightInput.value) weightInput.value = sanitized;
                weightInput.setCustomValidity("");
                updateSummary();
            });

            weightInput.addEventListener("blur", () => {
                if (!weightInput.value.trim()) return;
                const wholeOnly = draftService ? isWholeUnitType(draftService.type) : false;
                const parsed = parseFloat(weightInput.value);
                if (Number.isFinite(parsed) && parsed > 0) {
                    if (wholeOnly) {
                        weightInput.setCustomValidity(
                            /^\d+$/.test(weightInput.value.trim())
                                ? ""
                                : "Per-piece and fixed services require whole numbers only (e.g., 1, 2, 3)."
                        );
                    } else {
                        weightInput.value = formatQuantity(parsed);
                        weightInput.setCustomValidity("");
                    }
                    updateSummary();
                }
            });
        }

        // Add current service + quantity into the multi-service cart
        if (addItemBtn) {
            addItemBtn.addEventListener("click", (e) => {
                // Prevent the click from bubbling up to the document and closing the dropdown
                e.preventDefault();
                e.stopPropagation();

                if (
                    !ensureValidCustomerSelected(
                        "Please select a customer first before adding services."
                    )
                ) {
                    return;
                }

                if (serviceDropdown && !serviceDropdown.hiddenInput.value) {
                    serviceDropdown.resolveExactMatch();
                }

                if (!draftService || !serviceDropdown || !serviceDropdown.hiddenInput.value) {
                    if (serviceDropdown) {
                        serviceDropdown.input.setCustomValidity(
                            "Please select a laundry service before adding an item."
                        );
                        serviceDropdown.input.reportValidity();
                        serviceDropdown.input.focus();
                    }
                    return;
                }

                const wholeOnly = isWholeUnitType(draftService.type);
                const { value: qty, error } = parseDraftQuantity(wholeOnly);
                if (error || !qty) {
                    if (weightInput) {
                        weightInput.setCustomValidity(error || "Enter a valid quantity.");
                        weightInput.reportValidity();
                        weightInput.focus();
                    }
                    return;
                }

                const existingIndex = cartItems.findIndex(
                    (it) => it.service_id === draftService.service_id
                );

                if (existingIndex !== -1) {
                    const combined = roundCentavos(cartItems[existingIndex].quantity + qty);
                    if (combined > MAX_ORDER_QTY) {
                        if (weightInput) {
                            weightInput.setCustomValidity(
                                `Combined quantity cannot exceed ${MAX_ORDER_QTY}.`
                            );
                            weightInput.reportValidity();
                            weightInput.focus();
                        }
                        return;
                    }
                    cartItems[existingIndex].quantity = combined;
                } else {
                    if (cartItems.length >= MAX_ITEMS_PER_ORDER) {
                        if (serviceDropdown) {
                            serviceDropdown.input.setCustomValidity(
                                `Maximum of ${MAX_ITEMS_PER_ORDER} services per order reached.`
                            );
                            serviceDropdown.input.reportValidity();
                        }
                        return;
                    }
                    cartItems.push({ ...draftService, quantity: qty });
                }

                // Clear only Service & Quantity controls; keep Customer strictly locked
                if (serviceDropdown) serviceDropdown.clearSelection();
                if (weightInput) {
                    weightInput.value = "";
                    weightInput.setCustomValidity("");
                }
                resetDraftService();
                renderCart(true);

                if (serviceDropdown) serviceDropdown.input.focus();
            });
        }

        if (cartListEl) {
            cartListEl.addEventListener("click", (e) => {
                const removeBtn = e.target.closest(".order-cart-remove");
                if (!removeBtn) return;
                const idx = parseInt(removeBtn.dataset.index, 10);
                if (!Number.isNaN(idx) && idx >= 0 && idx < cartItems.length) {
                    cartItems.splice(idx, 1);
                    renderCart(false);
                }
            });
        }

        if (clearCartBtn) {
            clearCartBtn.addEventListener("click", () => {
                cartItems = [];
                renderCart(false);
            });
        }

        // =====================================================================
        // 3. DUAL EXPRESS SUBMIT VALIDATION (Place Order vs. Place Order & Pay)
        // =====================================================================
        const submitActionInput = $("orderSubmitAction");
        const placeOrderBtn = $("placeOrderBtn");
        const placeAndPayBtn = $("placeAndPayBtn");

        let pendingSubmitAction = "place_order";

        [placeOrderBtn, placeAndPayBtn].forEach((btn) => {
            if (!btn) return;
            btn.addEventListener("click", () => {
                pendingSubmitAction = btn.dataset.submitAction || "place_order";
            });
        });

        if (newOrderForm) {
            newOrderForm.addEventListener("submit", (e) => {
                if (
                    !ensureValidCustomerSelected(
                        "Please select a customer from the dropdown list."
                    )
                ) {
                    e.preventDefault();
                    return;
                }

                if (serviceDropdown && !serviceDropdown.hiddenInput.value) {
                    serviceDropdown.resolveExactMatch();
                }

                const hasDraftService = Boolean(
                    draftService && serviceDropdown && serviceDropdown.hiddenInput.value
                );
                const hasDraftQtyText = Boolean(weightInput && weightInput.value.trim());

                if (!hasDraftService && hasDraftQtyText && cartItems.length === 0) {
                    e.preventDefault();
                    if (serviceDropdown) {
                        serviceDropdown.input.setCustomValidity("Please select a laundry service.");
                        serviceDropdown.input.reportValidity();
                        serviceDropdown.input.focus();
                    }
                    return;
                }

                if (hasDraftService) {
                    const { value: draftQty, error } = parseDraftQuantity(
                        isWholeUnitType(draftService.type)
                    );
                    if (error || !draftQty) {
                        e.preventDefault();
                        if (weightInput) {
                            weightInput.setCustomValidity(error || "Enter a valid quantity.");
                            weightInput.reportValidity();
                            weightInput.focus();
                        }
                        return;
                    }

                    const existingMatch = cartItems.find(
                        (it) => it.service_id === draftService.service_id
                    );
                    if (
                        existingMatch &&
                        roundCentavos(existingMatch.quantity + draftQty) > MAX_ORDER_QTY
                    ) {
                        e.preventDefault();
                        if (weightInput) {
                            weightInput.setCustomValidity(
                                `Combined quantity cannot exceed ${MAX_ORDER_QTY}.`
                            );
                            weightInput.reportValidity();
                            weightInput.focus();
                        }
                        return;
                    }
                }

                const finalItems = buildEffectiveItems();
                if (finalItems.length === 0) {
                    e.preventDefault();
                    if (serviceDropdown) {
                        serviceDropdown.input.setCustomValidity(
                            "Please select at least one laundry service."
                        );
                        serviceDropdown.input.reportValidity();
                        serviceDropdown.input.focus();
                    }
                    return;
                }

                if (orderItemsJsonInput) {
                    const serialized = finalItems.map((it) => ({
                        service_id: it.service_id,
                        quantity: formatQuantity(it.quantity),
                    }));
                    orderItemsJsonInput.value = JSON.stringify(serialized);
                }

                const activeSubmitter = e.submitter || null;
                const chosenAction =
                    (activeSubmitter && activeSubmitter.dataset.submitAction) ||
                    pendingSubmitAction ||
                    "place_order";

                if (submitActionInput) submitActionInput.value = chosenAction;

                if (chosenAction === "place_and_pay") {
                    lockSubmitButton(placeAndPayBtn, "Opening Payments...");
                    lockSubmitButton(placeOrderBtn, null);
                } else {
                    lockSubmitButton(placeOrderBtn, "Placing Order...");
                    lockSubmitButton(placeAndPayBtn, null);
                }
            });
        }

        // =====================================================================
        // 4. PRE-SELECT CUSTOMER / SERVICE FROM URL (?customer_id=...&service_id=...)
        // =====================================================================
        const urlParams = new URLSearchParams(window.location.search);
        const chosenCustomer = urlParams.get("customer_id");
        const chosenService = urlParams.get("service_id");
        let didPreselect = false;

        if (chosenCustomer && customerDropdown) {
            const targetCustomer = customerDropdown.list.querySelector(
                `.searchable-item[data-id="${CSS.escape(chosenCustomer)}"]`
            );
            if (targetCustomer) {
                targetCustomer.click();
                didPreselect = true;
            }
        }

        if (chosenService && serviceDropdown) {
            const targetService = serviceDropdown.list.querySelector(
                `.searchable-item[data-id="${CSS.escape(chosenService)}"]`
            );
            if (targetService) {
                targetService.click();
                didPreselect = true;
            }
        }

        if (didPreselect) {
            if (chosenCustomer && !chosenService && serviceDropdown) {
                serviceDropdown.input.focus();
            } else if (chosenCustomer && chosenService && weightInput) {
                weightInput.focus();
            } else if (!chosenCustomer && chosenService && customerDropdown) {
                customerDropdown.input.focus();
            }

            urlParams.delete("customer_id");
            urlParams.delete("service_id");
            const remainingQuery = urlParams.toString();
            const cleanUrl = remainingQuery
                ? `${window.location.pathname}?${remainingQuery}`
                : window.location.pathname;
            window.history.replaceState({}, document.title, cleanUrl);
        }

        // =====================================================================
        // 5. CUSTOM FROSTED STATUS DROPDOWN & ON-THE-SPOT OWNER OVERRIDE MODAL
        // =====================================================================
        const orderTable = $("orderTable");
        const statusModal = $("updateStatusModal");
        const updateForm = $("updateStatusForm");
        const modalOrderNum = $("modalOrderNum");
        const closeModalBtn = $("closeStatusModal");
        const statusInput = $("newStatusSelect");
        const unpaidOrderHint = $("unpaidOrderHint");
        const saveStatusBtn = $("saveStatusBtn");

        // Custom WashWise frosted dropdown elements
        const statusDropdownWrap = $("statusDropdownWrap");
        const statusDropdownTrigger = $("statusDropdownTrigger");
        const statusTriggerDot = $("statusTriggerDot");
        const statusTriggerLabel = $("statusTriggerLabel");
        const statusTriggerSub = $("statusTriggerSub");
        const statusDropdownMenu = $("statusDropdownMenu");
        const statusOptionItems = statusDropdownMenu
            ? Array.from(statusDropdownMenu.querySelectorAll(".status-option-item"))
            : [];
        const completedOption = $("completedStatusOption");
        const completedOptionSub = $("completedOptionSub");

        // Cancellation & Owner Override elements
        const cancelSection = $("cancelSection");
        const paidCancelWarning = $("paidCancelWarning");
        const cancelReasonInput = $("cancelReasonInput");
        const cancelReasonCounter = $("cancelReasonCounter");
        const ownerOverrideSection = $("ownerOverrideSection");
        const ownerIdentifierInput = $("ownerOverrideIdentifier");
        const ownerPasswordInput = $("ownerOverridePassword");
        const toggleOverridePwdBtn = $("toggleOverridePwdBtn");
        const statusModalError = $("statusModalError");

        const isOwnerUser = Boolean(
            updateForm && (updateForm.dataset.userRole || "").trim() === "Owner"
        );

        let activeCurrentStatus = "";
        let activeOrderIsPaid = false;
        let isSubmittingStatus = false;

        const getStatusOptionByValue = (rawVal) => {
            const target = String(rawVal || "").trim().toLowerCase();
            return (
                statusOptionItems.find(
                    (btn) => (btn.dataset.value || "").toLowerCase() === target
                ) || null
            );
        };

        const getEnabledStatusOptions = () =>
            statusOptionItems.filter((btn) => !btn.disabled);

        const isStatusDropdownOpen = () =>
            Boolean(statusDropdownMenu && !statusDropdownMenu.hidden);

        const closeStatusDropdown = () => {
            if (!statusDropdownMenu) return;
            statusDropdownMenu.hidden = true;
            if (statusDropdownTrigger) {
                statusDropdownTrigger.setAttribute("aria-expanded", "false");
            }
        };

        const openStatusDropdown = () => {
            if (!statusDropdownMenu || isSubmittingStatus) return;
            statusDropdownMenu.hidden = false;
            if (statusDropdownTrigger) {
                statusDropdownTrigger.setAttribute("aria-expanded", "true");
            }
        };

        const isCancelStatusSelected = () =>
            Boolean(
                statusInput && CANCEL_STATUSES.has((statusInput.value || "").toLowerCase())
            );

        const getActionButtonLabel = () => {
            if (!isCancelStatusSelected()) return "Save Status";
            return isOwnerUser ? "Confirm Cancellation" : "Authorize & Cancel";
        };

        const showStatusModalError = (message) => {
            if (!statusModalError) return;
            statusModalError.textContent = message || "";
            statusModalError.hidden = !message;
        };

        const syncReasonCounter = () => {
            if (!cancelReasonInput || !cancelReasonCounter) return;
            const len = cancelReasonInput.value.length;
            cancelReasonCounter.textContent = `${len} / ${MAX_CANCEL_REASON_LEN}`;
            cancelReasonCounter.classList.toggle(
                "is-near-limit",
                len >= Math.floor(MAX_CANCEL_REASON_LEN * 0.85)
            );
        };

        const resetPasswordVisibility = () => {
            if (!ownerPasswordInput || !toggleOverridePwdBtn) return;
            ownerPasswordInput.type = "password";
            toggleOverridePwdBtn.textContent = "Show";
            toggleOverridePwdBtn.setAttribute("aria-pressed", "false");
            toggleOverridePwdBtn.setAttribute("aria-label", "Show Owner password");
            toggleOverridePwdBtn.title = "Show password";
        };

        const clearOverrideInputs = () => {
            if (cancelReasonInput) cancelReasonInput.value = "";
            if (ownerIdentifierInput) ownerIdentifierInput.value = "";
            if (ownerPasswordInput) ownerPasswordInput.value = "";
            resetPasswordVisibility();
            syncReasonCounter();
            showStatusModalError("");
        };

        const syncSaveStatusState = () => {
            if (!saveStatusBtn || !statusInput) return;

            const currentVal = (statusInput.value || "").toLowerCase();
            const isCancel = isCancelStatusSelected();
            const isSameAsCurrent = currentVal === activeCurrentStatus;
            const activeOpt = getStatusOptionByValue(currentVal);
            const isDisabledChoice = Boolean(!activeOpt || activeOpt.disabled);

            if (cancelSection) cancelSection.hidden = !isCancel;
            if (paidCancelWarning) paidCancelWarning.hidden = !(isCancel && activeOrderIsPaid);
            if (ownerOverrideSection) {
                ownerOverrideSection.hidden = !(isCancel && !isOwnerUser);
            }

            if (!isCancel) {
                // Wipe sensitive Owner credentials if user switches away from Cancel Order
                if (ownerPasswordInput) ownerPasswordInput.value = "";
                resetPasswordVisibility();
                showStatusModalError("");
            }

            if (statusDropdownTrigger) {
                statusDropdownTrigger.classList.toggle("is-danger-selected", isCancel);
            }

            saveStatusBtn.classList.toggle("is-danger", isCancel);
            if (!isSubmittingStatus) {
                saveStatusBtn.textContent = getActionButtonLabel();
                saveStatusBtn.disabled = isSameAsCurrent || isDisabledChoice;
            }
        };

        /**
         * Updates the hidden status input, frosted trigger display, active option
         * checkmark, and contextual Cancel/Owner Override panels in one step.
         */
        const selectStatusOption = (rawValue, { fromUser = false } = {}) => {
            const chosenOpt = getStatusOptionByValue(rawValue);
            if (!chosenOpt || chosenOpt.disabled) return false;

            const cleanVal = (chosenOpt.dataset.value || "").toLowerCase();
            if (statusInput) statusInput.value = cleanVal;

            if (statusTriggerLabel) {
                statusTriggerLabel.textContent = chosenOpt.dataset.label || cleanVal;
            }
            if (statusTriggerSub) {
                statusTriggerSub.textContent = chosenOpt.dataset.sub || "";
            }
            if (statusTriggerDot) {
                const dotClass = chosenOpt.dataset.dot || "dot-in-process";
                statusTriggerDot.className = `status-dot ${dotClass}`;
            }

            statusOptionItems.forEach((btn) => {
                btn.setAttribute("aria-selected", btn === chosenOpt ? "true" : "false");
            });

            syncSaveStatusState();

            if (fromUser) {
                closeStatusDropdown();
                if (isCancelStatusSelected() && cancelReasonInput) {
                    cancelReasonInput.focus();
                } else if (statusDropdownTrigger) {
                    statusDropdownTrigger.focus();
                }
            }
            return true;
        };

        const closeStatusModal = () => {
            if (!statusModal || isSubmittingStatus) return;
            closeStatusDropdown();
            statusModal.hidden = true;
            activeCurrentStatus = "";
            activeOrderIsPaid = false;
            clearOverrideInputs();
            if (cancelSection) cancelSection.hidden = true;
            if (paidCancelWarning) paidCancelWarning.hidden = true;
            if (ownerOverrideSection) ownerOverrideSection.hidden = true;
            if (statusDropdownTrigger) {
                statusDropdownTrigger.disabled = false;
                statusDropdownTrigger.classList.remove("is-danger-selected");
            }
            if (saveStatusBtn) {
                saveStatusBtn.classList.remove("is-danger", "is-busy");
                saveStatusBtn.disabled = false;
                saveStatusBtn.textContent = "Save Status";
            }
        };

        // Wire custom frosted dropdown interactions (click + keyboard navigation)
        if (statusDropdownTrigger && statusDropdownMenu) {
            statusDropdownTrigger.addEventListener("click", (e) => {
                e.stopPropagation();
                if (isSubmittingStatus) return;
                if (isStatusDropdownOpen()) {
                    closeStatusDropdown();
                } else {
                    openStatusDropdown();
                }
            });

            statusDropdownTrigger.addEventListener("keydown", (e) => {
                if (isSubmittingStatus) return;
                if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    openStatusDropdown();
                    const enabled = getEnabledStatusOptions();
                    if (!enabled.length) return;
                    const activeOpt = getStatusOptionByValue(statusInput ? statusInput.value : "");
                    const targetOpt =
                        activeOpt && !activeOpt.disabled
                            ? activeOpt
                            : e.key === "ArrowDown"
                            ? enabled[0]
                            : enabled[enabled.length - 1];
                    targetOpt.focus();
                }
            });

            statusOptionItems.forEach((optionBtn) => {
                optionBtn.addEventListener("click", () => {
                    if (optionBtn.disabled || isSubmittingStatus) return;
                    selectStatusOption(optionBtn.dataset.value, { fromUser: true });
                });
            });

            statusDropdownMenu.addEventListener("keydown", (e) => {
                const enabled = getEnabledStatusOptions();
                if (!enabled.length) return;
                const currentIdx = enabled.indexOf(document.activeElement);

                if (e.key === "ArrowDown") {
                    e.preventDefault();
                    const nextIdx = currentIdx === -1 ? 0 : (currentIdx + 1) % enabled.length;
                    enabled[nextIdx].focus();
                } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    const prevIdx =
                        currentIdx <= 0 ? enabled.length - 1 : currentIdx - 1;
                    enabled[prevIdx].focus();
                } else if (e.key === "Home") {
                    e.preventDefault();
                    enabled[0].focus();
                } else if (e.key === "End") {
                    e.preventDefault();
                    enabled[enabled.length - 1].focus();
                } else if (e.key === "Tab") {
                    closeStatusDropdown();
                }
            });
        }

        if (toggleOverridePwdBtn && ownerPasswordInput) {
            toggleOverridePwdBtn.addEventListener("click", () => {
                const revealing = ownerPasswordInput.type === "password";
                ownerPasswordInput.type = revealing ? "text" : "password";
                toggleOverridePwdBtn.textContent = revealing ? "Hide" : "Show";
                toggleOverridePwdBtn.setAttribute("aria-pressed", revealing ? "true" : "false");
                toggleOverridePwdBtn.setAttribute(
                    "aria-label",
                    revealing ? "Hide Owner password" : "Show Owner password"
                );
                toggleOverridePwdBtn.title = revealing ? "Hide password" : "Show password";
                ownerPasswordInput.focus();
            });
        }

        if (cancelReasonInput) {
            cancelReasonInput.addEventListener("input", () => {
                syncReasonCounter();
                showStatusModalError("");
            });
        }

        [ownerIdentifierInput, ownerPasswordInput].forEach((field) => {
            if (!field) return;
            field.addEventListener("input", () => showStatusModalError(""));
        });

        if (orderTable && statusModal && updateForm) {
            orderTable.addEventListener("click", (e) => {
                const btn = e.target.closest(".update-status-btn");
                if (!btn) return;

                const updateUrl = btn.dataset.updateUrl || "";
                const orderNum = btn.dataset.orderNum || "";
                const currentStatus = (btn.dataset.currentStatus || "").toLowerCase();
                const isPaid = btn.dataset.isPaid === "1";

                activeCurrentStatus = currentStatus;
                activeOrderIsPaid = isPaid;
                clearOverrideInputs();
                closeStatusDropdown();

                if (modalOrderNum) modalOrderNum.textContent = orderNum;
                updateForm.action = updateUrl;

                if (completedOption) {
                    const completedSubText = isPaid
                        ? "Claimed by Customer"
                        : "Requires Payment First";
                    completedOption.disabled = !isPaid;
                    completedOption.dataset.sub = completedSubText;
                    if (completedOptionSub) completedOptionSub.textContent = completedSubText;
                }
                if (unpaidOrderHint) unpaidOrderHint.hidden = isPaid;

                let defaultNextStatus = "in process";
                if (currentStatus === "pending") defaultNextStatus = "in process";
                else if (currentStatus === "in process") defaultNextStatus = "ready";
                else if (currentStatus === "ready") {
                    defaultNextStatus = isPaid ? "completed" : "ready";
                }

                if (statusDropdownTrigger) statusDropdownTrigger.disabled = false;
                if (saveStatusBtn) saveStatusBtn.classList.remove("is-busy");

                selectStatusOption(defaultNextStatus, { fromUser: false });

                statusModal.hidden = false;
                if (statusDropdownTrigger) statusDropdownTrigger.focus();
            });

            if (closeModalBtn) closeModalBtn.addEventListener("click", closeStatusModal);

            statusModal.addEventListener("click", (e) => {
                if (e.target === statusModal) {
                    closeStatusModal();
                    return;
                }
                if (
                    isStatusDropdownOpen() &&
                    statusDropdownWrap &&
                    !statusDropdownWrap.contains(e.target)
                ) {
                    closeStatusDropdown();
                }
            });

            updateForm.addEventListener("submit", async (e) => {
                e.preventDefault();
                if (isSubmittingStatus) return;

                closeStatusDropdown();

                const chosenVal = statusInput ? statusInput.value.toLowerCase() : "";
                if (!chosenVal || chosenVal === activeCurrentStatus) return;

                const chosenOpt = getStatusOptionByValue(chosenVal);
                if (!chosenOpt || chosenOpt.disabled) return;

                const isCancel = isCancelStatusSelected();
                showStatusModalError("");

                // Client-side validation for Cancellation & Staff Owner Override
                if (isCancel) {
                    const reason = cancelReasonInput ? cancelReasonInput.value.trim() : "";
                    if (reason.length < MIN_CANCEL_REASON_LEN) {
                        showStatusModalError(
                            `Please enter a brief reason for cancelling this order (at least ${MIN_CANCEL_REASON_LEN} characters).`
                        );
                        if (cancelReasonInput) cancelReasonInput.focus();
                        return;
                    }

                    if (!isOwnerUser) {
                        const ownerId = ownerIdentifierInput
                            ? ownerIdentifierInput.value.trim()
                            : "";
                        const ownerPwd = ownerPasswordInput ? ownerPasswordInput.value : "";

                        if (!ownerId) {
                            showStatusModalError(
                                "Please enter an active Owner username or email to authorize cancellation."
                            );
                            if (ownerIdentifierInput) ownerIdentifierInput.focus();
                            return;
                        }

                        if (!ownerPwd) {
                            showStatusModalError(
                                "Please enter the Owner password to authorize cancellation."
                            );
                            if (ownerPasswordInput) ownerPasswordInput.focus();
                            return;
                        }
                    }
                }

                const busyLabel = isCancel
                    ? isOwnerUser
                        ? "Cancelling..."
                        : "Authorizing..."
                    : "Updating...";

                isSubmittingStatus = true;
                lockSubmitButton(saveStatusBtn, busyLabel);
                if (closeModalBtn) closeModalBtn.disabled = true;
                if (statusDropdownTrigger) statusDropdownTrigger.disabled = true;

                try {
                    const response = await fetch(updateForm.action, {
                        method: "POST",
                        body: new FormData(updateForm),
                        headers: {
                            "X-Requested-With": "XMLHttpRequest",
                            Accept: "application/json",
                        },
                        credentials: "same-origin",
                        cache: "no-store",
                    });

                    // Handle expired session cleanly
                    const contentType = response.headers.get("content-type") || "";
                    if (response.status === 401 || response.redirected) {
                        window.location.assign("/login");
                        return;
                    }

                    if (!contentType.includes("application/json")) {
                        throw new Error("Unexpected server response. Please refresh the page.");
                    }

                    const payload = await response.json();

                    if (response.ok && payload && payload.ok) {
                        // Scrub Owner password immediately before reloading with flashed confirmation
                        if (ownerPasswordInput) ownerPasswordInput.value = "";
                        if (saveStatusBtn) saveStatusBtn.textContent = "Refreshing...";
                        window.location.reload();
                        return;
                    }

                    // Inline error: keep modal open and preserve entered reason & Owner username
                    const errMsg =
                        (payload && payload.message) ||
                        "Unable to update order status right now. Please try again.";
                    showStatusModalError(errMsg);

                    if (payload && payload.field === "owner_password" && ownerPasswordInput) {
                        ownerPasswordInput.value = "";
                        ownerPasswordInput.focus();
                    } else if (
                        payload &&
                        payload.field === "owner_identifier" &&
                        ownerIdentifierInput
                    ) {
                        ownerIdentifierInput.focus();
                    } else if (
                        payload &&
                        payload.field === "cancel_reason" &&
                        cancelReasonInput
                    ) {
                        cancelReasonInput.focus();
                    }
                } catch (err) {
                    console.error("[Orders Status Update] Request failed:", err);
                    showStatusModalError(
                        err.message ||
                            "Unable to reach the server. Please check your connection and try again."
                    );
                } finally {
                    // Only unlock if we did not trigger a reload on success
                    if (saveStatusBtn && saveStatusBtn.textContent !== "Refreshing...") {
                        isSubmittingStatus = false;
                        unlockSubmitButton(saveStatusBtn, getActionButtonLabel());
                        if (closeModalBtn) closeModalBtn.disabled = false;
                        if (statusDropdownTrigger) statusDropdownTrigger.disabled = false;
                        syncSaveStatusState();
                    }
                }
            });
        }

        // =====================================================================
        // 6. GLOBAL ESCAPE KEY HANDLER
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            closeOtherDropdowns(null);
            if (isStatusDropdownOpen()) {
                closeStatusDropdown();
                if (statusDropdownTrigger) statusDropdownTrigger.focus();
                return;
            }
            if (statusModal && !statusModal.hidden && !isSubmittingStatus) {
                closeStatusModal();
            }
        });
    });
})();