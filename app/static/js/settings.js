/*
SCRIPT: app/static/js/settings.js
DESCRIPTION: Handle client-side behavior for the organized 3-tab Owner Settings
             interface, including tab persistence/deep-links, SMS preview, KYC
             modals, Shop GCash QR upload/preview, Open-Meteo shop location
             autocomplete, and dynamic pricing rules.
*/

(() => {
    "use strict";

    const ALLOWED_QR_MIME_TYPES = new Set(["image/png", "image/jpeg", "image/webp"]);
    const ALLOWED_QR_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];
    const LOCATION_DEBOUNCE_MS = 300;
    const MIN_PRICING_CHARGE = 0;
    const MAX_PRICING_CHARGE = 10000;
    const SETTINGS_TAB_STORAGE_KEY = "washwise_settings_active_tab";

    // Maps section anchor hashes to their parent Settings tab
    const HASH_TO_TAB_MAP = {
        team: "team",
        teamaccesssection: "team",
        activeteamsection: "team",
        pricing: "pricing",
        pricingrulessection: "pricing",
        gcashqrsection: "pricing",
        comms: "comms",
        smstemplatesection: "comms",
        shoplocationsection: "comms",
    };

    /**
     * Safely reads the last opened Settings tab from sessionStorage.
     */
    function readSavedTab() {
        try {
            return window.sessionStorage.getItem(SETTINGS_TAB_STORAGE_KEY) || "";
        } catch (_err) {
            return "";
        }
    }

    /**
     * Safely persists the active Settings tab across form POST redirects.
     */
    function persistActiveTab(tabKey) {
        try {
            window.sessionStorage.setItem(SETTINGS_TAB_STORAGE_KEY, tabKey);
        } catch (_err) {
            // Ignore storage errors in restricted browsing modes
        }
    }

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
     * Formats a Peso value with thousand separators and 2 decimal places.
     */
    function formatPeso(value) {
        return Number(value || 0).toLocaleString("en-PH", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    }

    /**
     * Rounds a numeric amount to exact 2-decimal centavo precision.
     */
    function roundCentavos(value) {
        return Math.round((Number(value || 0) + Number.EPSILON) * 100) / 100;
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
        // 0. ORGANIZED 3-TAB NAVIGATION, DEEP-LINKING & REDIRECT PERSISTENCE
        // =====================================================================
        const tabsBar = $("settingsTabsBar");
        const tabButtons = tabsBar
            ? Array.from(tabsBar.querySelectorAll("[data-settings-tab]"))
            : [];
        const tabPanels = Array.from(document.querySelectorAll("[data-settings-panel]"));

        if (tabButtons.length > 0 && tabPanels.length > 0) {
            const validTabKeys = new Set(
                tabButtons.map((btn) => (btn.dataset.settingsTab || "").trim())
            );

            const resolveTabFromHash = (rawHash) => {
                const clean = String(rawHash || "")
                    .replace(/^#/, "")
                    .trim()
                    .toLowerCase();
                if (!clean) return "";
                const mapped = HASH_TO_TAB_MAP[clean] || clean;
                return validTabKeys.has(mapped) ? mapped : "";
            };

            const activateTab = (tabKey, { updateHash = false, focusBtn = false } = {}) => {
                const targetKey = validTabKeys.has(tabKey) ? tabKey : "team";

                tabButtons.forEach((btn) => {
                    const isActive = btn.dataset.settingsTab === targetKey;
                    btn.classList.toggle("is-active", isActive);
                    btn.setAttribute("aria-selected", isActive ? "true" : "false");
                    btn.setAttribute("tabindex", isActive ? "0" : "-1");
                    if (isActive && focusBtn) btn.focus();
                });

                tabPanels.forEach((panel) => {
                    panel.hidden = panel.dataset.settingsPanel !== targetKey;
                });

                persistActiveTab(targetKey);

                if (updateHash && window.history && typeof window.history.replaceState === "function") {
                    const nextHash = `#${targetKey}`;
                    if (window.location.hash !== nextHash) {
                        window.history.replaceState(null, "", nextHash);
                    }
                }
            };

            tabButtons.forEach((btn) => {
                btn.addEventListener("click", () => {
                    activateTab(btn.dataset.settingsTab, { updateHash: true });
                });
            });

            // Accessible Left/Right/Home/End keyboard navigation across Settings tabs
            tabsBar.addEventListener("keydown", (e) => {
                const currentIdx = tabButtons.indexOf(document.activeElement);
                if (currentIdx === -1) return;

                let nextIdx = -1;
                if (e.key === "ArrowRight") {
                    nextIdx = (currentIdx + 1) % tabButtons.length;
                } else if (e.key === "ArrowLeft") {
                    nextIdx = (currentIdx - 1 + tabButtons.length) % tabButtons.length;
                } else if (e.key === "Home") {
                    nextIdx = 0;
                } else if (e.key === "End") {
                    nextIdx = tabButtons.length - 1;
                }

                if (nextIdx !== -1) {
                    e.preventDefault();
                    activateTab(tabButtons[nextIdx].dataset.settingsTab, {
                        updateHash: true,
                        focusBtn: true,
                    });
                }
            });

            window.addEventListener("hashchange", () => {
                const hashTab = resolveTabFromHash(window.location.hash);
                if (hashTab) activateTab(hashTab);
            });

            // Priority: URL hash (#pricingRulesSection) > last opened tab > default 'team'
            const initialHash = window.location.hash || "";
            const hashTab = resolveTabFromHash(initialHash);
            const savedTab = readSavedTab();
            const initialTab =
                hashTab || (validTabKeys.has(savedTab) ? savedTab : "team");

            activateTab(initialTab);

            // Smoothly scroll to a specific section when arriving via a section anchor link
            if (initialHash.length > 1) {
                const anchorTarget = $(initialHash.slice(1));
                if (anchorTarget && typeof anchorTarget.scrollIntoView === "function") {
                    window.requestAnimationFrame(() => {
                        anchorTarget.scrollIntoView({ behavior: "smooth", block: "start" });
                    });
                }
            }
        }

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
        // 6. DYNAMIC SHOP LOCATION & WEATHER GEOCODING AUTOCOMPLETE
        // =====================================================================
        const locationForm = $("shopLocationForm");
        const locationSearchInput = $("shopLocationSearch");
        const locationResultsEl = $("shopLocationResults");
        const locationNameInput = $("shopLocationNameInput");
        const locationLatInput = $("shopLocationLatInput");
        const locationLonInput = $("shopLocationLonInput");
        const locationPreviewBox = $("shopLocationSelectedPreview");
        const locationPreviewLabel = $("shopLocationSelectedLabel");
        const locationPreviewCoords = $("shopLocationSelectedCoords");
        const locationErrorEl = $("shopLocationError");
        const saveLocationBtn = $("saveShopLocationBtn");

        let locationDebounceTimer = null;
        let locationFetchController = null;

        const showLocationError = (message) => {
            if (!locationErrorEl) return;
            locationErrorEl.textContent = message || "";
            locationErrorEl.hidden = !message;
        };

        const closeLocationDropdown = () => {
            if (!locationResultsEl) return;
            locationResultsEl.hidden = true;
            if (locationSearchInput) {
                locationSearchInput.setAttribute("aria-expanded", "false");
            }
        };

        const openLocationDropdown = () => {
            if (!locationResultsEl) return;
            locationResultsEl.hidden = false;
            if (locationSearchInput) {
                locationSearchInput.setAttribute("aria-expanded", "true");
            }
        };

        const clearSelectedLocation = () => {
            if (locationNameInput) locationNameInput.value = "";
            if (locationLatInput) locationLatInput.value = "";
            if (locationLonInput) locationLonInput.value = "";
            if (locationPreviewBox) locationPreviewBox.hidden = true;
            if (saveLocationBtn) saveLocationBtn.disabled = true;
        };

        const selectLocationItem = (item) => {
            if (!item) return;
            const latNum = Number(item.latitude);
            const lonNum = Number(item.longitude);
            if (!Number.isFinite(latNum) || !Number.isFinite(lonNum)) return;

            const cleanName = String(item.name || "").trim();
            const latStr = latNum.toFixed(4);
            const lonStr = lonNum.toFixed(4);

            if (locationSearchInput) locationSearchInput.value = cleanName;
            if (locationNameInput) locationNameInput.value = cleanName;
            if (locationLatInput) locationLatInput.value = latStr;
            if (locationLonInput) locationLonInput.value = lonStr;

            if (locationPreviewLabel) {
                locationPreviewLabel.textContent = `Ready to save: ${cleanName}`;
            }
            if (locationPreviewCoords) {
                locationPreviewCoords.textContent = `${latStr}, ${lonStr}`;
            }
            if (locationPreviewBox) {
                locationPreviewBox.hidden = false;
            }
            if (saveLocationBtn) {
                saveLocationBtn.disabled = false;
            }

            showLocationError("");
            closeLocationDropdown();
        };

        const renderLocationStatusMessage = (message) => {
            if (!locationResultsEl) return;
            const msgEl = document.createElement("div");
            msgEl.className = "location-result-btn";
            msgEl.style.cursor = "default";

            const metaSpan = document.createElement("span");
            metaSpan.className = "location-result-meta";
            metaSpan.textContent = message;

            msgEl.appendChild(metaSpan);
            locationResultsEl.replaceChildren(msgEl);
            openLocationDropdown();
        };

        const renderLocationResults = (items) => {
            if (!locationResultsEl) return;

            if (!Array.isArray(items) || items.length === 0) {
                renderLocationStatusMessage(
                    "No matching cities or municipalities found. Try another spelling."
                );
                return;
            }

            const fragment = document.createDocumentFragment();
            items.forEach((item) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "location-result-btn";
                btn.setAttribute("role", "option");

                const titleSpan = document.createElement("span");
                titleSpan.className = "location-result-title";
                titleSpan.textContent = String(item.name || "");

                const metaSpan = document.createElement("span");
                metaSpan.className = "location-result-meta";
                const coordsTxt = `${Number(item.latitude).toFixed(4)}, ${Number(item.longitude).toFixed(4)}`;
                metaSpan.textContent = item.subtitle
                    ? `${item.subtitle} • ${coordsTxt}`
                    : coordsTxt;

                btn.appendChild(titleSpan);
                btn.appendChild(metaSpan);

                btn.addEventListener("click", () => selectLocationItem(item));
                fragment.appendChild(btn);
            });

            locationResultsEl.replaceChildren(fragment);
            openLocationDropdown();
        };

        if (locationForm && locationSearchInput && locationResultsEl) {
            const geocodeBaseUrl =
                locationSearchInput.dataset.geocodeUrl || "/api/settings/geocode";

            const runLocationSearch = async (query) => {
                if (locationFetchController) {
                    locationFetchController.abort();
                }
                const controller = new AbortController();
                locationFetchController = controller;

                renderLocationStatusMessage("Searching locations...");

                try {
                    const url = `${geocodeBaseUrl}?q=${encodeURIComponent(query)}`;
                    const response = await fetch(url, {
                        method: "GET",
                        headers: { Accept: "application/json" },
                        credentials: "same-origin",
                        cache: "no-store",
                        signal: controller.signal,
                    });

                    const contentType = response.headers.get("content-type") || "";
                    if (!contentType.includes("application/json")) {
                        throw new Error("Session expired or invalid server response.");
                    }

                    const payload = await response.json();
                    if (!response.ok || !payload.ok) {
                        throw new Error(
                            payload.error || "Unable to search locations right now."
                        );
                    }

                    if (locationFetchController === controller) {
                        showLocationError("");
                        renderLocationResults(payload.results || []);
                    }
                } catch (err) {
                    if (err.name === "AbortError") return;
                    console.warn("[Settings Geocode] Lookup error:", err);
                    closeLocationDropdown();
                    showLocationError(
                        err.message ||
                            "Location search is unavailable. Please check your internet connection."
                    );
                } finally {
                    if (locationFetchController === controller) {
                        locationFetchController = null;
                    }
                }
            };

            locationSearchInput.addEventListener("input", () => {
                clearSelectedLocation();
                showLocationError("");

                if (locationDebounceTimer !== null) {
                    window.clearTimeout(locationDebounceTimer);
                    locationDebounceTimer = null;
                }

                const query = locationSearchInput.value.trim();
                if (query.length < 2) {
                    if (locationFetchController) {
                        locationFetchController.abort();
                        locationFetchController = null;
                    }
                    closeLocationDropdown();
                    return;
                }

                locationDebounceTimer = window.setTimeout(() => {
                    runLocationSearch(query);
                }, LOCATION_DEBOUNCE_MS);
            });

            // Keyboard arrow navigation between search input and dropdown suggestions
            locationSearchInput.addEventListener("keydown", (e) => {
                if (e.key === "ArrowDown" && !locationResultsEl.hidden) {
                    const firstOption = locationResultsEl.querySelector("button.location-result-btn");
                    if (firstOption) {
                        e.preventDefault();
                        firstOption.focus();
                    }
                } else if (e.key === "Enter" && (!locationLatInput.value || !locationLonInput.value)) {
                    // Prevent premature submission while user is still typing a search term
                    e.preventDefault();
                    const firstOption = locationResultsEl.querySelector("button.location-result-btn");
                    if (!locationResultsEl.hidden && firstOption) {
                        firstOption.click();
                    }
                }
            });

            locationResultsEl.addEventListener("keydown", (e) => {
                const options = Array.from(
                    locationResultsEl.querySelectorAll("button.location-result-btn")
                );
                if (!options.length) return;
                const currentIndex = options.indexOf(document.activeElement);

                if (e.key === "ArrowDown") {
                    e.preventDefault();
                    const nextIdx = (currentIndex + 1) % options.length;
                    options[nextIdx].focus();
                } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    if (currentIndex <= 0) {
                        locationSearchInput.focus();
                    } else {
                        options[currentIndex - 1].focus();
                    }
                }
            });

            document.addEventListener("click", (e) => {
                if (locationResultsEl.hidden) return;
                const searchWrap = locationSearchInput.closest(".location-search-wrap");
                if (searchWrap && !searchWrap.contains(e.target)) {
                    closeLocationDropdown();
                }
            });

            locationForm.addEventListener("submit", (e) => {
                const hasSelection =
                    Boolean(locationNameInput && locationNameInput.value.trim()) &&
                    Boolean(locationLatInput && locationLatInput.value.trim()) &&
                    Boolean(locationLonInput && locationLonInput.value.trim());

                if (!hasSelection) {
                    e.preventDefault();
                    showLocationError(
                        "Please select a matching city or municipality from the dropdown list before saving."
                    );
                    locationSearchInput.focus();
                    return;
                }

                if (saveLocationBtn) {
                    saveLocationBtn.textContent = "Saving Location...";
                }
            });
        }

        // =====================================================================
        // 7. DYNAMIC PRICING RULES LIVE PREVIEW & VALIDATION
        // =====================================================================
        const pricingForm = $("pricingRulesForm");
        const pricingAmountInput = $("minimumItemChargeInput");
        const pricingTypesGroup = $("pricingServiceTypesGroup");
        const pricingPreviewText = $("pricingLivePreviewText");
        const pricingErrorEl = $("pricingRulesError");
        const savePricingBtn = $("savePricingRulesBtn");

        if (pricingForm && pricingAmountInput && pricingTypesGroup) {
            const typeCheckboxes = Array.from(
                pricingTypesGroup.querySelectorAll('input[name="eligible_service_types"]')
            );

            const showPricingError = (message) => {
                if (!pricingErrorEl) return;
                pricingErrorEl.textContent = message || "";
                pricingErrorEl.hidden = !message;
            };

            const getSelectedServiceTypes = () =>
                typeCheckboxes
                    .filter((cb) => cb.checked)
                    .map((cb) => (cb.value || "").toLowerCase());

            const syncChipStyles = () => {
                typeCheckboxes.forEach((cb) => {
                    const chip = cb.closest(".pricing-type-chip");
                    if (chip) chip.classList.toggle("is-checked", cb.checked);
                });
            };

            const validatePricingInputs = () => {
                const rawStr = pricingAmountInput.value.trim();
                if (rawStr === "") {
                    return {
                        ok: false,
                        amount: null,
                        selectedTypes: getSelectedServiceTypes(),
                        error: "Please enter a valid minimum charge amount (use 0.00 to disable).",
                    };
                }

                const parsed = Number(rawStr);
                if (!Number.isFinite(parsed)) {
                    return {
                        ok: false,
                        amount: null,
                        selectedTypes: getSelectedServiceTypes(),
                        error: "Minimum charge must be a valid peso amount (e.g., 180.00).",
                    };
                }

                const rounded = roundCentavos(parsed);
                if (rounded < MIN_PRICING_CHARGE || rounded > MAX_PRICING_CHARGE) {
                    return {
                        ok: false,
                        amount: rounded,
                        selectedTypes: getSelectedServiceTypes(),
                        error: `Minimum charge must be between ₱${formatPeso(MIN_PRICING_CHARGE)} and ₱${formatPeso(MAX_PRICING_CHARGE)}.`,
                    };
                }

                const selectedTypes = getSelectedServiceTypes();
                if (rounded > 0 && selectedTypes.length === 0) {
                    return {
                        ok: false,
                        amount: rounded,
                        selectedTypes,
                        error: "Select at least one eligible service type, or set the minimum charge to ₱0.00 to disable it.",
                    };
                }

                return { ok: true, amount: rounded, selectedTypes, error: "" };
            };

            const syncPricingPreview = (showErrors = false) => {
                syncChipStyles();
                const check = validatePricingInputs();

                if (showErrors) {
                    showPricingError(check.ok ? "" : check.error);
                } else if (check.ok) {
                    showPricingError("");
                }

                if (!pricingPreviewText) return;

                if (!check.ok || check.amount === null) {
                    pricingPreviewText.textContent =
                        "Enter a valid peso amount and choose eligible service types to preview counter billing.";
                    return;
                }

                if (check.amount === 0) {
                    pricingPreviewText.textContent =
                        "Minimum charge disabled (₱0.00). New orders will be billed strictly by exact rate (e.g., 2 kg × ₱45.00 = ₱90.00).";
                    return;
                }

                // Adapt the sample order to match one of the Owner's currently checked service types
                let sampleLabel = "2 kg Wash & Dry × ₱45.00";
                let rawSample = 90;

                if (!check.selectedTypes.includes("per_kg")) {
                    if (check.selectedTypes.includes("per_piece")) {
                        sampleLabel = "1 pc Comforter × ₱120.00";
                        rawSample = 120;
                    } else if (check.selectedTypes.includes("fixed")) {
                        sampleLabel = "1 Fixed Service × ₱100.00";
                        rawSample = 100;
                    }
                }

                const billed = Math.max(rawSample, check.amount);
                const appliedNote =
                    billed > rawSample
                        ? ` (Min. charge ₱${formatPeso(check.amount)} applied)`
                        : " (Exceeds minimum — billed at exact rate)";

                pricingPreviewText.textContent =
                    `Sample: ${sampleLabel} = ₱${formatPeso(rawSample)} → Charged ₱${formatPeso(billed)}${appliedNote}`;
            };

            pricingAmountInput.addEventListener("input", () => syncPricingPreview(false));

            pricingAmountInput.addEventListener("blur", () => {
                const rawStr = pricingAmountInput.value.trim();
                const parsed = Number(rawStr);
                if (rawStr !== "" && Number.isFinite(parsed) && parsed >= 0) {
                    pricingAmountInput.value = roundCentavos(parsed).toFixed(2);
                }
                syncPricingPreview(true);
            });

            typeCheckboxes.forEach((cb) => {
                cb.addEventListener("change", () => syncPricingPreview(true));
            });

            pricingForm.addEventListener("submit", (e) => {
                const check = validatePricingInputs();
                if (!check.ok) {
                    e.preventDefault();
                    showPricingError(check.error);
                    if (check.amount === null || check.amount < 0 || check.amount > MAX_PRICING_CHARGE) {
                        pricingAmountInput.focus();
                    }
                    return;
                }

                pricingAmountInput.value = check.amount.toFixed(2);
                showPricingError("");
                if (savePricingBtn) {
                    savePricingBtn.textContent = "Saving Pricing...";
                }
            });

            syncPricingPreview(false);
        }

        // =====================================================================
        // 8. SHARED ESCAPE HANDLER & SAFE DOUBLE-SUBMIT PROTECTION
        // =====================================================================
        document.addEventListener("keydown", (e) => {
            if (e.key !== "Escape") return;
            if (locationResultsEl && !locationResultsEl.hidden) {
                closeLocationDropdown();
                if (locationSearchInput) locationSearchInput.focus();
            }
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