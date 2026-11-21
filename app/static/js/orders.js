/* ==========================================================================
   MODULE: app/static/js/orders.js
   DESCRIPTION: Searchable customer/service dropdowns (stale-ID safe and
                mutual-exclusion aware), dynamic unit affix & step syncing,
                live Peso total computation, non-negative quantity clamping,
                pagination-safe Update Status modal with smart next-step
                defaulting, double-submit locks, and Escape key handling.
   ========================================================================== */

(() => {
    "use strict";

    const MAX_ORDER_QTY = 500;

    function formatPesoAmount(value) {
        return Number(value || 0).toLocaleString("en-PH", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    }

    function lockSubmitButton(btn, busyText) {
        if (!btn) return;
        btn.disabled = true;
        btn.classList.add("is-busy");
        if (busyText) btn.textContent = busyText;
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
        // 1. SEARCHABLE DROPDOWN WIDGET (STALE-ID SAFE + AUTO FILTER RESET)
        // =====================================================================
        function setupSearchableDropdown(inputId, listId, hiddenId, callbacks = {}) {
            const input = $(inputId);
            const list = $(listId);
            const hiddenInput = $(hiddenId);
            if (!input || !list || !hiddenInput) return null;

            const items = Array.from(list.querySelectorAll(".searchable-item"));
            const emptyMsg = list.querySelector(".searchable-empty");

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

                if (emptyMsg) {
                    emptyMsg.hidden = matches > 0;
                }
            }

            input.addEventListener("focus", () => {
                closeOtherDropdowns(closeList);
                // Show all options when re-focusing a confirmed selection so switching is effortless
                filterItems(hiddenInput.value ? "" : input.value);
                list.hidden = false;
            });

            input.addEventListener("input", () => {
                // Immediately clear hidden ID on manual edits to prevent submitting a stale selection
                if (hiddenInput.value) {
                    hiddenInput.value = "";
                    if (typeof callbacks.onClear === "function") {
                        callbacks.onClear();
                    }
                }
                input.setCustomValidity("");
                closeOtherDropdowns(closeList);
                filterItems(input.value);
                list.hidden = false;
            });

            items.forEach((item) => {
                item.addEventListener("click", () => {
                    input.value = item.dataset.name || "";
                    hiddenInput.value = item.dataset.id || "";
                    input.setCustomValidity("");
                    list.hidden = true;
                    if (typeof callbacks.onSelect === "function") {
                        callbacks.onSelect(item);
                    }
                });
            });

            document.addEventListener("click", (e) => {
                if (!input.contains(e.target) && !list.contains(e.target)) {
                    list.hidden = true;
                    if (!hiddenInput.value && input.value.trim()) {
                        input.value = "";
                    }
                }
            });

            return { input, list, hiddenInput, closeList };
        }

        // =====================================================================
        // 2. CUSTOMER & SERVICE DROPDOWNS + LIVE TOTAL & DYNAMIC UNIT AFFIX
        // =====================================================================
        const customerDropdown = setupSearchableDropdown(
            "customer_search",
            "customer_list",
            "customer_id"
        );

        let currentServicePrice = 0;
        let currentServiceName = "";
        let currentServiceUnit = "kg";
        let currentServiceType = "per_kg";

        const weightInput = $("weight_kg");
        const weightUnitAffix = $("weightUnitAffix");
        const totalInput = $("total_amount");
        const summaryService = $("summaryService");
        const summaryRate = $("summaryRate");
        const summaryWeight = $("summaryWeight");

        function updateTotal() {
            if (!weightInput) return;

            let rawVal = parseFloat(weightInput.value);
            if (Number.isNaN(rawVal) || rawVal < 0) {
                rawVal = 0;
                if (weightInput.value !== "" && parseFloat(weightInput.value) < 0) {
                    weightInput.value = "0";
                }
            }

            const total = currentServicePrice * rawVal;
            if (totalInput) {
                totalInput.value = formatPesoAmount(total);
            }

            if (summaryService) {
                summaryService.textContent = currentServiceName || "—";
            }

            if (summaryRate) {
                if (currentServiceName) {
                    const unitSuffix =
                        currentServiceType === "fixed" &&
                        (!currentServiceUnit || currentServiceUnit.toLowerCase() === "fixed")
                            ? "fixed"
                            : `/ ${currentServiceUnit}`;
                    summaryRate.textContent = `₱${formatPesoAmount(currentServicePrice)} ${unitSuffix}`;
                } else {
                    summaryRate.textContent = "—";
                }
            }

            if (summaryWeight) {
                summaryWeight.textContent =
                    rawVal > 0 ? `${rawVal} ${currentServiceUnit}` : "—";
            }
        }

        function resetServiceSelection() {
            currentServicePrice = 0;
            currentServiceName = "";
            currentServiceUnit = "kg";
            currentServiceType = "per_kg";

            if (weightUnitAffix) weightUnitAffix.textContent = "kg / pcs";
            if (weightInput) {
                weightInput.step = "0.5";
                weightInput.min = "0.1";
            }
            updateTotal();
        }

        const serviceDropdown = setupSearchableDropdown(
            "service_search",
            "service_list",
            "service_id",
            {
                onSelect: (selectedItem) => {
                    currentServicePrice = parseFloat(selectedItem.dataset.price) || 0;
                    currentServiceName = selectedItem.dataset.name || "";
                    currentServiceUnit = selectedItem.dataset.unit || "kg";
                    currentServiceType = selectedItem.dataset.type || "per_kg";

                    if (weightUnitAffix) {
                        weightUnitAffix.textContent = currentServiceUnit;
                    }

                    if (weightInput) {
                        const isWholeUnit =
                            currentServiceType === "per_piece" || currentServiceType === "fixed";
                        weightInput.step = isWholeUnit ? "1" : "0.5";
                        weightInput.min = isWholeUnit ? "1" : "0.1";
                        weightInput.setCustomValidity("");
                    }

                    updateTotal();
                },
                onClear: resetServiceSelection,
            }
        );

        if (weightInput) {
            weightInput.addEventListener("keydown", (e) => {
                if (e.key === "-" || e.key === "+" || e.key === "e" || e.key === "E") {
                    e.preventDefault();
                }
                if (e.key === "ArrowDown" && (parseFloat(weightInput.value) || 0) <= 0) {
                    e.preventDefault();
                    weightInput.value = "0";
                }
            });

            weightInput.addEventListener("input", () => {
                weightInput.setCustomValidity("");
                updateTotal();
            });

            weightInput.addEventListener("change", () => {
                const parsed = parseFloat(weightInput.value);
                if (weightInput.value !== "" && (Number.isNaN(parsed) || parsed < 0)) {
                    weightInput.value = "0";
                    updateTotal();
                }
            });
        }

        // =====================================================================
        // 3. NEW ORDER SUBMIT VALIDATION + DOUBLE-SUBMIT GUARD
        // =====================================================================
        const newOrderForm = $("newOrderForm");
        const placeOrderBtn = $("placeOrderBtn");

        if (newOrderForm) {
            newOrderForm.addEventListener("submit", (e) => {
                if (customerDropdown && !customerDropdown.hiddenInput.value) {
                    e.preventDefault();
                    customerDropdown.input.setCustomValidity(
                        "Please select a customer from the dropdown list."
                    );
                    customerDropdown.input.reportValidity();
                    customerDropdown.input.focus();
                    return;
                }

                if (serviceDropdown && !serviceDropdown.hiddenInput.value) {
                    e.preventDefault();
                    serviceDropdown.input.setCustomValidity(
                        "Please select a laundry service from the dropdown list."
                    );
                    serviceDropdown.input.reportValidity();
                    serviceDropdown.input.focus();
                    return;
                }

                if (weightInput) {
                    const qty = parseFloat(weightInput.value);
                    if (Number.isNaN(qty) || qty <= 0 || qty > MAX_ORDER_QTY) {
                        e.preventDefault();
                        weightInput.setCustomValidity(
                            `Enter a valid quantity greater than 0 (max ${MAX_ORDER_QTY}).`
                        );
                        weightInput.reportValidity();
                        weightInput.focus();
                        return;
                    }
                }

                lockSubmitButton(placeOrderBtn, "Placing Order...");
            });
        }

        // =====================================================================
        // 4. PRE-SELECT SERVICE FROM URL (?service_id=...)
        // =====================================================================
        const chosenService = new URLSearchParams(window.location.search).get("service_id");
        if (chosenService && serviceDropdown) {
            const targetItem = serviceDropdown.list.querySelector(
                `.searchable-item[data-id="${CSS.escape(chosenService)}"]`
            );
            if (targetItem) targetItem.click();
        }

        // =====================================================================
        // 5. PAGINATION-SAFE UPDATE STATUS MODAL (PAYMENT-GATED & NEXT-STEP SMART)
        // =====================================================================
        const orderTable = $("orderTable");
        const statusModal = $("updateStatusModal");
        const updateForm = $("updateStatusForm");
        const modalOrderNum = $("modalOrderNum");
        const closeModalBtn = $("closeStatusModal");
        const completedOption = $("completedStatusOption");
        const unpaidOrderHint = $("unpaidOrderHint");
        const statusSelect = $("newStatusSelect");
        const saveStatusBtn = $("saveStatusBtn");

        let activeCurrentStatus = "";

        const syncSaveStatusState = () => {
            if (!saveStatusBtn || !statusSelect) return;
            const isSameAsCurrent = statusSelect.value === activeCurrentStatus;
            const selectedOpt = statusSelect.options[statusSelect.selectedIndex];
            const isDisabledChoice = Boolean(selectedOpt && selectedOpt.disabled);

            saveStatusBtn.disabled = isSameAsCurrent || isDisabledChoice;
        };

        const closeStatusModal = () => {
            if (!statusModal) return;
            statusModal.hidden = true;
            activeCurrentStatus = "";
        };

        if (orderTable && statusModal && updateForm) {
            orderTable.addEventListener("click", (e) => {
                const btn = e.target.closest(".update-status-btn");
                if (!btn) return;

                const updateUrl = btn.dataset.updateUrl || "";
                const orderNum = btn.dataset.orderNum || "";
                const currentStatus = (btn.dataset.currentStatus || "").toLowerCase();
                const isPaid = btn.dataset.isPaid === "1";

                activeCurrentStatus = currentStatus;
                if (modalOrderNum) modalOrderNum.textContent = orderNum;
                updateForm.action = updateUrl;

                if (completedOption) {
                    completedOption.disabled = !isPaid;
                    completedOption.textContent = isPaid
                        ? "Completed (Claimed by Customer)"
                        : "Completed (Requires Payment First)";
                }

                if (unpaidOrderHint) {
                    unpaidOrderHint.hidden = isPaid;
                }

                // Default dropdown to the logical next step in the laundry lifecycle
                if (statusSelect) {
                    if (currentStatus === "pending") {
                        statusSelect.value = "in process";
                    } else if (currentStatus === "in process") {
                        statusSelect.value = "ready";
                    } else if (currentStatus === "ready") {
                        statusSelect.value = isPaid ? "completed" : "ready";
                    } else {
                        statusSelect.value = "in process";
                    }
                }

                if (saveStatusBtn) {
                    saveStatusBtn.classList.remove("is-busy");
                    saveStatusBtn.textContent = "Save Status";
                }
                syncSaveStatusState();

                statusModal.hidden = false;
                if (statusSelect) statusSelect.focus();
            });

            if (statusSelect) {
                statusSelect.addEventListener("change", syncSaveStatusState);
            }

            if (closeModalBtn) {
                closeModalBtn.addEventListener("click", closeStatusModal);
            }

            statusModal.addEventListener("click", (e) => {
                if (e.target === statusModal) closeStatusModal();
            });

            updateForm.addEventListener("submit", (e) => {
                if (statusSelect && statusSelect.value === activeCurrentStatus) {
                    e.preventDefault();
                    return;
                }
                lockSubmitButton(saveStatusBtn, "Updating...");
            });
        }

        // =====================================================================
        // 6. GLOBAL ESCAPE KEY HANDLER
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            closeOtherDropdowns(null);
            if (statusModal && !statusModal.hidden) {
                closeStatusModal();
            }
        });
    });
})();