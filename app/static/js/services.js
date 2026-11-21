/* ==========================================================================
   MODULE: app/static/js/services.js
   DESCRIPTION: Controls 3D service flip cards (Owner & Staff) and Owner-only
                Add, Edit, and Delete modals with smart unit presets, client-
                side image checks, double-submit guards, and Escape handling.
   ========================================================================== */

(() => {
    "use strict";

    const MAX_IMAGE_BYTES = 5 * 1024 * 1024; // 5 MB (mirrors backend limit)
    const ALLOWED_IMAGE_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);
    const ALLOWED_IMAGE_EXTS = new Set([".jpg", ".jpeg", ".png", ".webp"]);

    const DEFAULT_UNIT_BY_TYPE = {
        per_kg: "kg",
        per_piece: "piece",
        fixed: "load",
    };

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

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
         * Blocks minus signs and scientific notation keys inside price inputs.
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
        const saveAddServiceBtn = $("saveAddServiceBtn");

        const closeAddModal = () => {
            if (!addServiceModal) return;
            addServiceModal.hidden = true;
        };

        if (openAddServiceBtn && addServiceModal) {
            bindNonNegativePriceGuard(addServicePrice);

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
                    if (!validateImageInput(addServiceImage)) {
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
        const closeEditServiceModalBtn = $("closeEditServiceModal");
        const saveEditServiceBtn = $("saveEditServiceBtn");

        const closeEditModal = () => {
            if (!editServiceModal) return;
            editServiceModal.hidden = true;
        };

        if (editServiceModal && editServiceForm) {
            bindNonNegativePriceGuard(editServicePrice);

            if (editServiceImage) {
                editServiceImage.addEventListener("change", () => {
                    validateImageInput(editServiceImage);
                });
            }

            document.querySelectorAll(".edit-service-btn").forEach((btn) => {
                btn.addEventListener("click", (e) => {
                    e.stopPropagation();

                    const id = btn.dataset.id;
                    if (editServiceName) editServiceName.textContent = btn.dataset.name || "";
                    if (editServicePrice) editServicePrice.value = btn.dataset.price || "0.00";
                    if (editServiceUnit) editServiceUnit.value = btn.dataset.unit || "";
                    if (editServiceDesc) editServiceDesc.value = btn.dataset.desc || "";
                    if (editServiceImage) {
                        editServiceImage.value = "";
                        editServiceImage.setCustomValidity("");
                    }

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
                if (!validateImageInput(editServiceImage)) {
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