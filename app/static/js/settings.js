/* ==========================================================================
   MODULE: app/static/js/settings.js
   DESCRIPTION: Client-side controller for the Owner Settings page.
                Manages protected Valid ID inspection previews, Glassmorphism
                decline confirmations, real-time SMS E-Receipt previews with
                character counting, and double-submit prevention.
   ========================================================================== */

(() => {
    "use strict";

    document.addEventListener("DOMContentLoaded", () => {
        const $ = (id) => document.getElementById(id);

        // =====================================================================
        // 1. LIVE SMS GREETING PREVIEW & CHARACTER COUNTER
        // =====================================================================
        const smsInput = $("sms_template");
        const smsPreviewGreeting = $("smsPreviewGreeting");
        const smsCharCounter = $("smsCharCounter");

        if (smsInput && smsPreviewGreeting && smsCharCounter) {
            const maxLen = parseInt(smsCharCounter.dataset.maxLength, 10) || 300;
            const fallbackPreview =
                "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!";

            const syncSmsPreview = () => {
                const rawVal = smsInput.value;
                const trimmed = rawVal.trim();
                const length = rawVal.length;

                smsPreviewGreeting.textContent = trimmed || fallbackPreview;
                smsCharCounter.textContent = `${length} / ${maxLen} chars`;
                smsCharCounter.classList.toggle("is-near-limit", length >= Math.floor(maxLen * 0.85));
            };

            smsInput.addEventListener("input", syncSmsPreview);
            syncSmsPreview();
        }

        // =====================================================================
        // 2. PROTECTED VALID ID INSPECTION MODAL (OWNER ONLY)
        // =====================================================================
        const idModal = $("idPreviewModal");
        const idNameEl = $("idPreviewName");
        const idRoleEl = $("idPreviewRole");
        const idLoadingEl = $("idPreviewLoading");
        const idErrorEl = $("idPreviewError");
        const idImgEl = $("idPreviewImg");
        const closeIdBtn = $("closeIdPreviewBtn");

        const closeIdModal = () => {
            if (!idModal) return;
            idModal.hidden = true;
            if (idImgEl) {
                idImgEl.onload = null;
                idImgEl.onerror = null;
                idImgEl.hidden = true;
                idImgEl.removeAttribute("src");
            }
        };

        if (idModal && idImgEl) {
            document.querySelectorAll("[data-view-id-url]").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const url = btn.dataset.viewIdUrl;
                    if (!url) return;

                    if (idNameEl) idNameEl.textContent = btn.dataset.userName || "Applicant";
                    if (idRoleEl) idRoleEl.textContent = btn.dataset.userRole || "Staff";

                    if (idLoadingEl) idLoadingEl.hidden = false;
                    if (idErrorEl) idErrorEl.hidden = true;
                    idImgEl.hidden = true;
                    idImgEl.removeAttribute("src");

                    idModal.hidden = false;

                    idImgEl.onload = () => {
                        if (idLoadingEl) idLoadingEl.hidden = true;
                        if (idErrorEl) idErrorEl.hidden = true;
                        idImgEl.hidden = false;
                    };

                    idImgEl.onerror = () => {
                        if (idLoadingEl) idLoadingEl.hidden = true;
                        idImgEl.hidden = true;
                        if (idErrorEl) idErrorEl.hidden = false;
                    };

                    // Append timestamp query parameter to bypass stale in-memory image state
                    const sep = url.includes("?") ? "&" : "?";
                    idImgEl.src = `${url}${sep}t=${Date.now()}`;
                });
            });

            if (closeIdBtn) {
                closeIdBtn.addEventListener("click", closeIdModal);
            }
            idModal.addEventListener("click", (e) => {
                if (e.target === idModal) closeIdModal();
            });
        }

        // =====================================================================
        // 3. GLASSMORPHISM DECLINE CONFIRMATION MODAL
        // =====================================================================
        const declineModal = $("declineUserModal");
        const declineNameEl = $("declineUserName");
        const declineRoleEl = $("declineUserRole");
        const cancelDeclineBtn = $("cancelDeclineBtn");
        const confirmDeclineBtn = $("confirmDeclineBtn");

        let pendingDeclineFormId = null;

        const closeDeclineModal = () => {
            if (!declineModal) return;
            declineModal.hidden = true;
            pendingDeclineFormId = null;
            if (confirmDeclineBtn) confirmDeclineBtn.disabled = false;
        };

        if (declineModal) {
            document.querySelectorAll("[data-decline-form]").forEach((btn) => {
                btn.addEventListener("click", () => {
                    pendingDeclineFormId = btn.dataset.declineForm || null;
                    if (!pendingDeclineFormId) return;

                    if (declineNameEl) {
                        declineNameEl.textContent = btn.dataset.userName || "Pending Applicant";
                    }
                    if (declineRoleEl) {
                        declineRoleEl.textContent = btn.dataset.userRole || "Staff";
                    }
                    if (confirmDeclineBtn) confirmDeclineBtn.disabled = false;
                    declineModal.hidden = false;
                });
            });

            if (cancelDeclineBtn) {
                cancelDeclineBtn.addEventListener("click", closeDeclineModal);
            }

            if (confirmDeclineBtn) {
                confirmDeclineBtn.addEventListener("click", () => {
                    const targetForm = pendingDeclineFormId ? $(pendingDeclineFormId) : null;
                    if (!targetForm) {
                        closeDeclineModal();
                        return;
                    }
                    confirmDeclineBtn.disabled = true;
                    targetForm.submit();
                });
            }

            declineModal.addEventListener("click", (e) => {
                if (e.target === declineModal) closeDeclineModal();
            });
        }

        // =====================================================================
        // 4. SHARED ESCAPE HANDLER & DOUBLE-SUBMIT PROTECTION
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (idModal && !idModal.hidden) closeIdModal();
            if (declineModal && !declineModal.hidden) closeDeclineModal();
        });

        document.querySelectorAll(".js-once-form").forEach((form) => {
            form.addEventListener("submit", () => {
                const submitBtn = form.querySelector('button[type="submit"], button:not([type])');
                if (submitBtn) submitBtn.disabled = true;
            });
        });
    });
})();