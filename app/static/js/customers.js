/* ==========================================================================
   MODULE: app/static/js/customers.js
   DESCRIPTION: Controls live PH mobile number validation & normalization,
                dual-action submit handling (Save Customer vs. Save & Order)
                with synchronized hidden intent and double-submit locking,
                event-delegated Edit and Deactivate Customer modals (with
                Staff-aware focus handling), and Escape key closing.
   ========================================================================== */

(() => {
    "use strict";

    // Mirrors backend _PH_MOBILE_PATTERN in app/routes/customers.py
    const PH_MOBILE_REGEX = /^(?:\+63|63|0)(9\d{9})$/;

    /**
     * Parses a raw Philippine mobile string and returns 09XXXXXXXXX if valid.
     */
    function normalizePhMobile(rawValue) {
        const cleaned = String(rawValue || "").replace(/[\s\-().]+/g, "").trim();
        const match = PH_MOBILE_REGEX.exec(cleaned);
        return match ? `0${match[1]}` : null;
    }

    /**
     * Sanitizes characters live so letters and stray symbols cannot be entered.
     */
    function sanitizePhoneInput(rawValue) {
        const trimmedStart = String(rawValue || "").replace(/^\s+/, "");
        const hasLeadingPlus = trimmedStart.startsWith("+");
        const body = trimmedStart.replace(/[^0-9\s-]/g, "");
        return hasLeadingPlus ? `+${body}` : body;
    }

    /**
     * Validates a phone input using HTML5 inline constraint messaging and
     * normalizes valid numbers into 09XXXXXXXXX format.
     */
    function validatePhMobileInput(inputEl, reportError = true) {
        if (!inputEl) return true;
        inputEl.setCustomValidity("");

        const raw = inputEl.value.trim();
        if (!raw) return true; // Defer empty check to native required attribute

        const normalized = normalizePhMobile(raw);
        if (!normalized) {
            inputEl.setCustomValidity(
                "Enter a valid PH mobile number (e.g., 09171234567 or +639171234567)."
            );
            if (reportError) inputEl.reportValidity();
            return false;
        }

        inputEl.value = normalized;
        return true;
    }

    /**
     * Locks a button once a valid form submission starts to prevent duplicates.
     */
    function lockSubmitButton(btn, busyText) {
        if (!btn) return;
        btn.disabled = true;
        btn.classList.add("is-busy");
        if (busyText) btn.textContent = busyText;
    }

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        /**
         * Attaches live sanitization and blur normalization to a PH mobile field.
         */
        function bindPhMobileField(inputEl) {
            if (!inputEl) return;

            inputEl.addEventListener("input", () => {
                const sanitized = sanitizePhoneInput(inputEl.value);
                if (sanitized !== inputEl.value) {
                    inputEl.value = sanitized;
                }
                inputEl.setCustomValidity("");
            });

            inputEl.addEventListener("blur", () => {
                if (inputEl.value.trim()) {
                    const normalized = normalizePhMobile(inputEl.value);
                    if (normalized) {
                        inputEl.value = normalized;
                        inputEl.setCustomValidity("");
                    }
                }
            });
        }

        // =====================================================================
        // 1. ADD NEW CUSTOMER FORM (DUAL SUBMIT INTENT + PH MOBILE GUARD)
        // =====================================================================
        const addForm = $("addCustomerForm");
        const addContactInput = $("contact_number");
        const submitActionInput = $("customerSubmitAction");
        const saveCustomerBtn = $("saveCustomerBtn");
        const saveAndOrderBtn = $("saveAndOrderBtn");

        let pendingSubmitAction = "save";

        bindPhMobileField(addContactInput);

        // Track clicked submit button as a fallback for browsers without e.submitter
        [saveCustomerBtn, saveAndOrderBtn].forEach((btn) => {
            if (!btn) return;
            btn.addEventListener("click", () => {
                pendingSubmitAction = btn.dataset.submitAction || "save";
            });
        });

        if (addForm) {
            addForm.addEventListener("submit", (e) => {
                if (!validatePhMobileInput(addContactInput, true)) {
                    e.preventDefault();
                    return;
                }

                // Resolve exact submitter (Enter key defaults cleanly to "save")
                const activeSubmitter = e.submitter || null;
                const chosenAction =
                    (activeSubmitter && activeSubmitter.dataset.submitAction) ||
                    pendingSubmitAction ||
                    "save";

                if (submitActionInput) {
                    submitActionInput.value = chosenAction;
                }

                // Lock both submit controls so the user cannot fire a second request
                if (chosenAction === "save_and_order") {
                    lockSubmitButton(saveAndOrderBtn, "Opening Orders...");
                    lockSubmitButton(saveCustomerBtn, null);
                } else {
                    lockSubmitButton(saveCustomerBtn, "Saving...");
                    lockSubmitButton(saveAndOrderBtn, null);
                }
            });
        }

        // =====================================================================
        // 2. EDIT CUSTOMER MODAL CONTROLLER
        // =====================================================================
        const customerTable = $("customerTable");
        const editModal = $("editCustomerModal");
        const editForm = $("editCustomerForm");
        const closeEditBtn = $("closeEditModal");
        const saveEditBtn = $("saveEditCustomerBtn");

        const fnameInput = $("editCustFname");
        const lnameInput = $("editCustLname");
        const contactInput = $("editCustContact");
        const addressInput = $("editCustAddress");

        bindPhMobileField(contactInput);

        const closeEditModal = () => {
            if (!editModal) return;
            editModal.hidden = true;
        };

        if (editModal && editForm) {
            if (closeEditBtn) {
                closeEditBtn.addEventListener("click", closeEditModal);
            }

            editModal.addEventListener("click", (e) => {
                if (e.target === editModal) closeEditModal();
            });

            editForm.addEventListener("submit", (e) => {
                if (!validatePhMobileInput(contactInput, true)) {
                    e.preventDefault();
                    return;
                }
                lockSubmitButton(saveEditBtn, "Saving...");
            });
        }

        // =====================================================================
        // 3. DEACTIVATE CUSTOMER CONFIRMATION MODAL (OWNER ONLY)
        // =====================================================================
        const deactivateModal = $("deactivateCustomerModal");
        const deactivateNameEl = $("deactivateCustomerName");
        const confirmDeactivateBtn = $("confirmDeactivateCustBtn");
        const closeDeactivateBtn = $("closeDeactivateCustModal");
        let targetDeactivateFormId = null;

        const closeDeactivateModal = () => {
            if (!deactivateModal) return;
            deactivateModal.hidden = true;
            targetDeactivateFormId = null;
        };

        if (deactivateModal) {
            if (closeDeactivateBtn) {
                closeDeactivateBtn.addEventListener("click", closeDeactivateModal);
            }

            deactivateModal.addEventListener("click", (e) => {
                if (e.target === deactivateModal) closeDeactivateModal();
            });

            if (confirmDeactivateBtn) {
                confirmDeactivateBtn.addEventListener("click", () => {
                    if (!targetDeactivateFormId) return;
                    const formEl = $(targetDeactivateFormId);
                    if (formEl) {
                        lockSubmitButton(confirmDeactivateBtn, "Deactivating...");
                        formEl.submit();
                    }
                });
            }
        }

        // =====================================================================
        // 4. EVENT-DELEGATED TABLE ROW ACTIONS (PAGINATION-SAFE)
        // =====================================================================
        if (customerTable) {
            customerTable.addEventListener("click", (e) => {
                const editBtn = e.target.closest(".edit-cust-btn");
                if (editBtn && editModal && editForm) {
                    const id = editBtn.dataset.id;
                    if (fnameInput) fnameInput.value = editBtn.dataset.fname || "";
                    if (lnameInput) lnameInput.value = editBtn.dataset.lname || "";
                    if (contactInput) {
                        contactInput.value = editBtn.dataset.contact || "";
                        contactInput.setCustomValidity("");
                    }
                    if (addressInput) addressInput.value = editBtn.dataset.address || "";

                    editForm.action = `/customer/edit/${encodeURIComponent(id)}`;
                    editModal.hidden = false;

                    // Focus first editable field based on Owner vs. Staff RBAC lock
                    if (fnameInput && !fnameInput.readOnly) {
                        fnameInput.focus();
                    } else if (contactInput) {
                        contactInput.focus();
                    }
                    return;
                }

                const deactivateBtn = e.target.closest(".deactivate-cust-btn");
                if (deactivateBtn && deactivateModal) {
                    const id = deactivateBtn.dataset.id;
                    if (deactivateNameEl) {
                        deactivateNameEl.textContent = deactivateBtn.dataset.name || "";
                    }
                    targetDeactivateFormId = `deactivateCustForm-${id}`;
                    deactivateModal.hidden = false;
                }
            });
        }

        // =====================================================================
        // 5. GLOBAL ESCAPE KEY HANDLER FOR CUSTOMER MODALS
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (editModal && !editModal.hidden) closeEditModal();
            if (deactivateModal && !deactivateModal.hidden) closeDeactivateModal();
        });
    });
})();