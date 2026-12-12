/*
SCRIPT: app/static/js/services.js
DESCRIPTION: Handle client-side behavior for the services interface, including
             3D flip cards, image validation, and per-service minimum charge
             rule controls in the Add and Edit Service modals.
*/

(() => {
    "use strict";

    const MAX_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB (mirrors backend limit)
    const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
    const ALLOWED_IMAGE_EXTS = new Set([".jpg", ".jpeg", ".png", ".webp"]);
    const MIN_CUSTOM_CHARGE = 0.01;
    const MAX_CUSTOM_CHARGE = 10000;

    const DEFAULT_UNIT_BY_TYPE = {
        per_kg: "kg",
        per_piece: "piece",
        fixed: "load",
    };

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        /**
         * Rounds a numeric peso amount to exact 2-decimal centavo precision.
         */
        function roundCentavos(value) {
            return Math.round((Number(value || 0) + Number.EPSILON) * 100) / 100;
        }

        /**
         * Validates an optional photo input for format and 5 MB max size.
         * Uses native HTML5 constraint validation so feedback appears inline.
         */
        function validateImageInput(fileInput) {
            if (!fileInput) return true;
            fileInput.setCustomValidity("");

            const file = fileInput.files && fileInput.files[0];
            if (!file) return true;

            const lowerName = (file.name || "").toLowerCase();
            const dotIdx = lowerName.lastIndexOf(".");
            const ext = dotIdx >= 0 ? lowerName.slice(dotIdx) : "";

            const mimeAllowed = !file.type || ALLOWED_IMAGE_TYPES.has(file.type);
            const extAllowed = ALLOWED_IMAGE_EXTS.has(ext);

            if (!mimeAllowed || !extAllowed) {
                fileInput.setCustomValidity(
                    "Invalid image format. Please choose a JPG, PNG, or WEBP file."
                );
                fileInput.reportValidity();
                return false;
            }

            if (file.size > MAX_IMAGE_BYTES) {
                fileInput.setCustomValidity("Service photo must not exceed 5 MB.");
                fileInput.reportValidity();
                return false;
            }

            return true;
        }

        /**
         * Blocks minus signs, plus signs, and scientific notation keys inside price inputs.
         */
        function bindNonNegativePriceGuard(priceInput) {
            if (!priceInput) return;
            priceInput.addEventListener("keydown", (e) => {
                if (e.key === "-" || e.key === "e" || e.key === "E" || e.key === "+") {
                    e.preventDefault();
                }
            });
        }

        /**
         * Shows or hides the custom minimum charge peso input based on the
         * selected per-service pricing mode ('default' | 'custom' | 'none').
         */
        function syncCustomMinField(
            modeSelect,
            wrapEl,
            amountInput,
            { focusOnCustom = false } = {}
        ) {
            if (!modeSelect || !wrapEl || !amountInput) return;
            const isCustom = (modeSelect.value || "default").toLowerCase() === "custom";

            wrapEl.hidden = !isCustom;
            amountInput.disabled = !isCustom;
            amountInput.required = isCustom;
            amountInput.setCustomValidity("");

            if (isCustom && focusOnCustom) {
                amountInput.focus();
            }
        }

        /**
         * Validates the per-service custom minimum charge input before form submit.
         */
        function validateCustomMinInput(modeSelect, amountInput) {
            if (!modeSelect || !amountInput) return true;
            amountInput.setCustomValidity("");

            const mode = (modeSelect.value || "default").toLowerCase();
            if (mode !== "custom") return true;

            const rawVal = amountInput.value.trim();
            if (!rawVal) {
                amountInput.setCustomValidity(
                    "Please enter a custom minimum charge amount (e.g., 250.00)."
                );
                amountInput.reportValidity();
                amountInput.focus();
                return false;
            }

            const parsed = Number(rawVal);
            if (!Number.isFinite(parsed)) {
                amountInput.setCustomValidity(
                    "Custom minimum charge must be a valid peso amount."
                );
                amountInput.reportValidity();
                amountInput.focus();
                return false;
            }

            const rounded = roundCentavos(parsed);
            if (rounded < MIN_CUSTOM_CHARGE || rounded > MAX_CUSTOM_CHARGE) {
                amountInput.setCustomValidity(
                    `Custom minimum charge must be between ₱${MIN_CUSTOM_CHARGE.toFixed(2)} and ₱${MAX_CUSTOM_CHARGE.toLocaleString("en-PH", { minimumFractionDigits: 2 })}.`
                );
                amountInput.reportValidity();
                amountInput.focus();
                return false;
            }

            amountInput.value = rounded.toFixed(2);
            return true;
        }

        /**
         * Locks a submit button once a valid form submission begins.
         */
        function lockSubmitButton(btn, busyText) {
            if (!btn) return;
            btn.disabled = true;
            btn.classList.add("is-busy");
            if (busyText) btn.textContent = busyText;
        }

        // =====================================================================
        // 1. 3D SERVICE FLIP CARDS (OWNER & STAFF)
        // =====================================================================
        document.querySelectorAll(".flip-btn").forEach((btn) => {
            btn.addEventListener("click", (e) => {
                e.stopPropagation();
                const card = btn.closest(".service-card");
                if (card) card.classList.add("is-flipped");
            });
        });

        document.querySelectorAll(".flip-back-btn").forEach((btn) => {
            btn.addEventListener("click", (e) => {
                e.stopPropagation();
                const card = btn.closest(".service-card");
                if (card) card.classList.remove("is-flipped");
            });
        });

        // =====================================================================
        // 2. ADD SERVICE MODAL (OWNER ONLY)
        // =====================================================================
        const addServiceModal = $("addServiceModal");
        const addServiceForm = $("addServiceForm");
        const openAddServiceBtn = $("openAddServiceModal");
        const closeAddModalBtn = $("closeAddModal");
        const addServiceName = $("addServiceName");
        const addServiceType = $("addServiceType");
        const addServicePrice = $("addServicePrice");
        const addServiceUnit = $("addServiceUnit");
        const addServiceImage = $("addServiceImage");
        const addServiceMinMode = $("addServiceMinMode");
        const addCustomMinWrap = $("addCustomMinWrap");
        const addServiceCustomMin = $("addServiceCustomMin");
        const saveAddServiceBtn = $("saveAddServiceBtn");

        const closeAddModal = () => {
            if (!addServiceModal) return;
            addServiceModal.hidden = true;
        };

        if (openAddServiceBtn && addServiceModal) {
            bindNonNegativePriceGuard(addServicePrice);
            bindNonNegativePriceGuard(addServiceCustomMin);

            // Auto-sync default unit label when pricing type changes unless customized
            if (addServiceType && addServiceUnit) {
                const syncDefaultUnit = () => {
                    const currentVal = addServiceUnit.value.trim().toLowerCase();
                    const isDefaultOrBlank =
                        !currentVal || Object.values(DEFAULT_UNIT_BY_TYPE).includes(currentVal);
                    if (isDefaultOrBlank) {
                        addServiceUnit.value = DEFAULT_UNIT_BY_TYPE[addServiceType.value] || "kg";
                    }
                };
                addServiceType.addEventListener("change", syncDefaultUnit);
            }

            if (addServiceMinMode && addCustomMinWrap && addServiceCustomMin) {
                addServiceMinMode.addEventListener("change", () => {
                    syncCustomMinField(
                        addServiceMinMode,
                        addCustomMinWrap,
                        addServiceCustomMin,
                        { focusOnCustom: true }
                    );
                });

                addServiceCustomMin.addEventListener("input", () => {
                    addServiceCustomMin.setCustomValidity("");
                });

                syncCustomMinField(addServiceMinMode, addCustomMinWrap, addServiceCustomMin);
            }

            if (addServiceImage) {
                addServiceImage.addEventListener("change", () => {
                    validateImageInput(addServiceImage);
                });
            }

            openAddServiceBtn.addEventListener("click", () => {
                if (addServiceForm) addServiceForm.reset();
                if (addServiceImage) addServiceImage.setCustomValidity("");
                if (addServiceType && addServiceUnit) {
                    addServiceUnit.value = DEFAULT_UNIT_BY_TYPE[addServiceType.value] || "kg";
                }
                if (addServiceMinMode) addServiceMinMode.value = "default";
                if (addServiceCustomMin) addServiceCustomMin.value = "";
                syncCustomMinField(addServiceMinMode, addCustomMinWrap, addServiceCustomMin);

                addServiceModal.hidden = false;
                if (addServiceName) addServiceName.focus();
            });

            if (closeAddModalBtn) {
                closeAddModalBtn.addEventListener("click", closeAddModal);
            }

            addServiceModal.addEventListener("click", (e) => {
                if (e.target === addServiceModal) closeAddModal();
            });

            if (addServiceForm) {
                addServiceForm.addEventListener("submit", (e) => {
                    if (
                        !validateImageInput(addServiceImage) ||
                        !validateCustomMinInput(addServiceMinMode, addServiceCustomMin)
                    ) {
                        e.preventDefault();
                        return;
                    }
                    lockSubmitButton(saveAddServiceBtn, "Saving...");
                });
            }
        }

        // =====================================================================
        // 3. EDIT SERVICE MODAL (OWNER ONLY)
        // =====================================================================
        const editServiceModal = $("editServiceModal");
        const editServiceForm = $("editServiceForm");
        const editServiceName = $("editServiceName");
        const editServicePrice = $("editServicePrice");
        const editServiceUnit = $("editServiceUnit");
        const editServiceDesc = $("editServiceDesc");
        const editServiceImage = $("editServiceImage");
        const editServiceMinMode = $("editServiceMinMode");
        const editCustomMinWrap = $("editCustomMinWrap");
        const editServiceCustomMin = $("editServiceCustomMin");
        const closeEditServiceModalBtn = $("closeEditServiceModal");
        const saveEditServiceBtn = $("saveEditServiceBtn");

        const closeEditModal = () => {
            if (!editServiceModal) return;
            editServiceModal.hidden = true;
        };

        if (editServiceModal && editServiceForm) {
            bindNonNegativePriceGuard(editServicePrice);
            bindNonNegativePriceGuard(editServiceCustomMin);

            if (editServiceMinMode && editCustomMinWrap && editServiceCustomMin) {
                editServiceMinMode.addEventListener("change", () => {
                    syncCustomMinField(
                        editServiceMinMode,
                        editCustomMinWrap,
                        editServiceCustomMin,
                        { focusOnCustom: true }
                    );
                });

                editServiceCustomMin.addEventListener("input", () => {
                    editServiceCustomMin.setCustomValidity("");
                });

                syncCustomMinField(editServiceMinMode, editCustomMinWrap, editServiceCustomMin);
            }

            if (editServiceImage) {
                editServiceImage.addEventListener("change", () => {
                    validateImageInput(editServiceImage);
                });
            }

            document.querySelectorAll(".edit-service-btn").forEach((btn) => {
                btn.addEventListener("click", (e) => {
                    e.stopPropagation();

                    const id = btn.dataset.id;
                    const minMode = (btn.dataset.minMode || "default").toLowerCase();
                    const customMinVal = btn.dataset.customMin || "";

                    if (editServiceName) editServiceName.textContent = btn.dataset.name || "";
                    if (editServicePrice) editServicePrice.value = btn.dataset.price || "0.00";
                    if (editServiceUnit) editServiceUnit.value = btn.dataset.unit || "";
                    if (editServiceDesc) editServiceDesc.value = btn.dataset.desc || "";
                    if (editServiceImage) {
                        editServiceImage.value = "";
                        editServiceImage.setCustomValidity("");
                    }
                    if (editServiceMinMode) {
                        editServiceMinMode.value = ["default", "custom", "none"].includes(minMode)
                            ? minMode
                            : "default";
                    }
                    if (editServiceCustomMin) {
                        editServiceCustomMin.value = customMinVal;
                    }
                    syncCustomMinField(
                        editServiceMinMode,
                        editCustomMinWrap,
                        editServiceCustomMin
                    );

                    editServiceForm.action = `/services/edit/${encodeURIComponent(id)}`;
                    editServiceModal.hidden = false;
                    if (editServicePrice) editServicePrice.focus();
                });
            });

            if (closeEditServiceModalBtn) {
                closeEditServiceModalBtn.addEventListener("click", closeEditModal);
            }

            editServiceModal.addEventListener("click", (e) => {
                if (e.target === editServiceModal) closeEditModal();
            });

            editServiceForm.addEventListener("submit", (e) => {
                if (
                    !validateImageInput(editServiceImage) ||
                    !validateCustomMinInput(editServiceMinMode, editServiceCustomMin)
                ) {
                    e.preventDefault();
                    return;
                }
                lockSubmitButton(saveEditServiceBtn, "Saving...");
            });
        }

        // =====================================================================
        // 4. DELETE / DEACTIVATE SERVICE CONFIRMATION MODAL (OWNER ONLY)
        // =====================================================================
        const deactivateModal = $("deactivateServiceModal");
        const deactivateName = $("deactivateServiceName");
        const confirmDeactivateBtn = $("confirmDeactivateBtn");
        const closeDeactivateModalBtn = $("closeDeactivateModal");
        let currentDeactivateFormId = null;

        const closeDeactivateModal = () => {
            if (!deactivateModal) return;
            deactivateModal.hidden = true;
            currentDeactivateFormId = null;
        };

        if (deactivateModal) {
            document.querySelectorAll(".deactivate-service-btn").forEach((btn) => {
                btn.addEventListener("click", (e) => {
                    e.stopPropagation();
                    const id = btn.dataset.id;
                    if (deactivateName) deactivateName.textContent = btn.dataset.name || "";
                    currentDeactivateFormId = `deactivateForm-${id}`;
                    deactivateModal.hidden = false;
                });
            });

            if (closeDeactivateModalBtn) {
                closeDeactivateModalBtn.addEventListener("click", closeDeactivateModal);
            }

            deactivateModal.addEventListener("click", (e) => {
                if (e.target === deactivateModal) closeDeactivateModal();
            });

            if (confirmDeactivateBtn) {
                confirmDeactivateBtn.addEventListener("click", () => {
                    if (!currentDeactivateFormId) return;
                    const targetForm = $(currentDeactivateFormId);
                    if (targetForm) {
                        lockSubmitButton(confirmDeactivateBtn, "Deleting...");
                        targetForm.submit();
                    }
                });
            }
        }

        // =====================================================================
        // 5. GLOBAL ESCAPE KEY HANDLER FOR SERVICE MODALS
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (addServiceModal && !addServiceModal.hidden) closeAddModal();
            if (editServiceModal && !editServiceModal.hidden) closeEditModal();
            if (deactivateModal && !deactivateModal.hidden) closeDeactivateModal();
        });
    });
})();