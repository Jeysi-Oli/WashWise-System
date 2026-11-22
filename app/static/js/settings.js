/* ==========================================================================
   MODULE: app/static/js/settings.js
   DESCRIPTION: Client-side controller for the Owner Settings page.
                Manages real-time SMS E-Receipt previews with character
                counting, protected Valid ID inspection previews,
                Glassmorphism decline confirmations, Shop GCash QR upload
                validation with instant local image previews, enlarged QR
                preview & removal modals, Escape key handling, and safe
                double-submit prevention.
   ========================================================================== */

(() => {
    "use strict";

    const ALLOWED_QR_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
    const ALLOWED_QR_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];

    /**
     * Formats raw byte size into a clean human-readable label (KB or MB).
     */
    function formatFileSize(bytes) {
        const size = Number(bytes || 0);
        if (size >= 1024 * 1024) {
            return `${(size / (1024 * 1024)).toFixed(2)} MB`;
        }
        return `${Math.max(1, Math.round(size / 1024))} KB`;
    }

    /**
     * Checks if a selected file matches allowed QR image MIME types or extensions.
     */
    function isAllowedQrFile(file) {
        if (!file) return false;
        const mime = (file.type || "").toLowerCase();
        if (mime && ALLOWED_QR_MIME_TYPES.has(mime)) return true;

        const lowerName = (file.name || "").toLowerCase();
        return ALLOWED_QR_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    }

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
                smsCharCounter.classList.toggle(
                    "is-near-limit",
                    length >= Math.floor(maxLen * 0.85)
                );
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
        // 3. GLASSMORPHISM DECLINE ACCOUNT CONFIRMATION MODAL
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
        // 4. SHOP GCASH QR UPLOAD VALIDATION & INSTANT LOCAL PREVIEW
        // =====================================================================
        const qrUploadForm = $("gcashQrUploadForm");
        const qrFileInput = $("gcash_qr_image");
        const qrUploadError = $("qrUploadError");
        const qrPreviewBox = $("qrUploadPreviewBox");
        const qrPreviewMeta = $("qrUploadPreviewMeta");
        const qrPreviewImg = $("qrUploadPreviewImg");
        const uploadQrBtn = $("uploadGcashQrBtn");

        let activePreviewObjectUrl = null;

        const revokeLocalPreviewUrl = () => {
            if (activePreviewObjectUrl) {
                URL.revokeObjectURL(activePreviewObjectUrl);
                activePreviewObjectUrl = null;
            }
        };

        const resetQrUploadPreview = () => {
            revokeLocalPreviewUrl();
            if (qrPreviewBox) qrPreviewBox.hidden = true;
            if (qrPreviewImg) qrPreviewImg.removeAttribute("src");
            if (qrPreviewMeta) qrPreviewMeta.textContent = "—";
        };

        const showQrUploadError = (message) => {
            if (!qrUploadError) return;
            qrUploadError.textContent = message || "";
            qrUploadError.hidden = !message;
        };

        const validateSelectedQrFile = () => {
            if (!qrFileInput) return true;
            const file = qrFileInput.files && qrFileInput.files[0];

            if (!file) {
                resetQrUploadPreview();
                showQrUploadError("");
                return false;
            }

            const maxMb = parseInt(qrFileInput.dataset.maxMb, 10) || 5;
            const maxBytes = maxMb * 1024 * 1024;

            if (!isAllowedQrFile(file)) {
                resetQrUploadPreview();
                qrFileInput.value = "";
                showQrUploadError(
                    "Invalid file format. Please select a PNG, JPG, JPEG, or WEBP image."
                );
                return false;
            }

            if (file.size > maxBytes) {
                resetQrUploadPreview();
                qrFileInput.value = "";
                showQrUploadError(
                    `File is too large (${formatFileSize(file.size)}). Maximum allowed size is ${maxMb} MB.`
                );
                return false;
            }

            // Valid file selected — render instant local preview before server upload
            showQrUploadError("");
            revokeLocalPreviewUrl();
            activePreviewObjectUrl = URL.createObjectURL(file);

            if (qrPreviewImg) {
                qrPreviewImg.src = activePreviewObjectUrl;
            }
            if (qrPreviewMeta) {
                qrPreviewMeta.textContent = `${file.name} (${formatFileSize(file.size)})`;
            }
            if (qrPreviewBox) {
                qrPreviewBox.hidden = false;
            }
            return true;
        };

        if (qrFileInput) {
            qrFileInput.addEventListener("change", validateSelectedQrFile);
        }

        if (qrUploadForm) {
            qrUploadForm.addEventListener("submit", (e) => {
                if (!validateSelectedQrFile()) {
                    e.preventDefault();
                    if (qrFileInput) qrFileInput.focus();
                    return;
                }
                if (uploadQrBtn) {
                    uploadQrBtn.textContent = "Uploading QR...";
                }
            });
        }

        window.addEventListener("beforeunload", revokeLocalPreviewUrl);

        // =====================================================================
        // 5. ENLARGED SHOP GCASH QR MODAL & REMOVE CONFIRMATION MODAL
        // =====================================================================
        const settingsQrBtn = $("settingsGcashQrBtn");
        const settingsQrZoomModal = $("settingsQrZoomModal");
        const settingsQrZoomImg = $("settingsQrZoomImg");
        const closeSettingsQrZoomBtn = $("closeSettingsQrZoomBtn");

        const closeSettingsQrZoom = () => {
            if (!settingsQrZoomModal) return;
            settingsQrZoomModal.hidden = true;
        };

        if (settingsQrBtn && settingsQrZoomModal && settingsQrZoomImg) {
            settingsQrBtn.addEventListener("click", () => {
                const qrSrc = settingsQrBtn.dataset.qrSrc;
                if (!qrSrc) return;
                settingsQrZoomImg.src = qrSrc;
                settingsQrZoomModal.hidden = false;
                if (closeSettingsQrZoomBtn) closeSettingsQrZoomBtn.focus();
            });

            if (closeSettingsQrZoomBtn) {
                closeSettingsQrZoomBtn.addEventListener("click", closeSettingsQrZoom);
            }
            settingsQrZoomModal.addEventListener("click", (e) => {
                if (e.target === settingsQrZoomModal) closeSettingsQrZoom();
            });
        }

        const openRemoveQrModalBtn = $("openRemoveQrModalBtn");
        const removeGcashQrForm = $("removeGcashQrForm");
        const removeGcashQrModal = $("removeGcashQrModal");
        const cancelRemoveQrBtn = $("cancelRemoveQrBtn");
        const confirmRemoveQrBtn = $("confirmRemoveQrBtn");

        const closeRemoveQrModal = () => {
            if (!removeGcashQrModal) return;
            removeGcashQrModal.hidden = true;
            if (confirmRemoveQrBtn) {
                confirmRemoveQrBtn.disabled = false;
                confirmRemoveQrBtn.textContent = "Yes, Remove";
            }
        };

        if (openRemoveQrModalBtn && removeGcashQrModal && removeGcashQrForm) {
            openRemoveQrModalBtn.addEventListener("click", () => {
                removeGcashQrModal.hidden = false;
                if (cancelRemoveQrBtn) cancelRemoveQrBtn.focus();
            });

            if (cancelRemoveQrBtn) {
                cancelRemoveQrBtn.addEventListener("click", closeRemoveQrModal);
            }

            if (confirmRemoveQrBtn) {
                confirmRemoveQrBtn.addEventListener("click", () => {
                    confirmRemoveQrBtn.disabled = true;
                    confirmRemoveQrBtn.classList.add("is-busy");
                    confirmRemoveQrBtn.textContent = "Removing...";
                    removeGcashQrForm.submit();
                });
            }

            removeGcashQrModal.addEventListener("click", (e) => {
                if (e.target === removeGcashQrModal) closeRemoveQrModal();
            });
        }

        // =====================================================================
        // 6. SHARED ESCAPE HANDLER & SAFE DOUBLE-SUBMIT PROTECTION
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (settingsQrZoomModal && !settingsQrZoomModal.hidden) closeSettingsQrZoom();
            if (removeGcashQrModal && !removeGcashQrModal.hidden) closeRemoveQrModal();
            if (idModal && !idModal.hidden) closeIdModal();
            if (declineModal && !declineModal.hidden) closeDeclineModal();
        });

        document.querySelectorAll(".js-once-form").forEach((form) => {
            form.addEventListener("submit", (e) => {
                if (e.defaultPrevented) return;
                const submitBtn = form.querySelector(
                    'button[type="submit"], button:not([type])'
                );
                if (submitBtn) {
                    submitBtn.disabled = true;
                    submitBtn.classList.add("is-busy");
                }
            });
        });
    });
})();