/* ==========================================================================
   MODULE: app/static/js/auth.js
   DESCRIPTION: Client-side authentication controller for WashWise.
                Manages password strength and confirmation validation,
                accessible password visibility toggles, server-signed
                liveness challenge flows, multi-face handling, and camera
                stream cleanup.
   ========================================================================== */

document.addEventListener("DOMContentLoaded", () => {

    // =========================================================================
    // 0. SHARED UI UTILITIES (PASSWORD TOGGLES, CHALLENGE API, CAPTURE, THEME)
    // =========================================================================

    /**
     * Synchronizes a password toggle button's SVG icons and accessibility
     * attributes with the current type of its linked password input.
     */
    function syncPasswordToggleUI(btn, input) {
        const isVisible = input.type === "text";
        const label = isVisible ? "Hide password" : "Show password";

        btn.classList.toggle("is-visible", isVisible);
        btn.setAttribute("aria-pressed", isVisible ? "true" : "false");
        btn.setAttribute("aria-label", label);
        btn.setAttribute("title", label);

        const openIcon = btn.querySelector(".icon-eye-open");
        const closedIcon = btn.querySelector(".icon-eye-closed");

        if (openIcon) {
            if (isVisible) {
                openIcon.removeAttribute("hidden");
            } else {
                openIcon.setAttribute("hidden", "");
            }
        }

        if (closedIcon) {
            if (isVisible) {
                closedIcon.setAttribute("hidden", "");
            } else {
                closedIcon.removeAttribute("hidden");
            }
        }
    }

    /**
     * Binds all show/hide password toggle buttons referencing a target input ID.
     * Displays the slashed eye while hidden and the regular eye while visible.
     */
    function initPasswordToggles() {
        const toggleButtons = document.querySelectorAll("[data-toggle-password]");
        toggleButtons.forEach((btn) => {
            const targetId = btn.getAttribute("data-toggle-password");
            const input = targetId ? document.getElementById(targetId) : null;
            if (!input) return;

            // Enforce non-submit button behavior and synchronize initial icon state
            btn.setAttribute("type", "button");
            syncPasswordToggleUI(btn, input);

            btn.addEventListener("click", () => {
                input.type = input.type === "password" ? "text" : "password";
                syncPasswordToggleUI(btn, input);
            });
        });
    }

    /**
     * Requests a fresh server-signed, single-use liveness challenge from Flask.
     */
    async function fetchLivenessChallenge(mode) {
        try {
            const response = await fetch(
                `/api/auth/liveness-challenge?mode=${encodeURIComponent(mode)}`,
                {
                    method: "GET",
                    headers: { Accept: "application/json" },
                    credentials: "same-origin",
                }
            );
            const data = await response.json().catch(() => null);
            if (!response.ok || !data || !data.success) {
                return {
                    ok: false,
                    locked: Boolean(data && data.locked),
                    error: (data && data.error) || "Unable to start face scan session. Please try again.",
                };
            }
            return { ok: true, data };
        } catch (err) {
            console.error("[Auth] Failed to fetch liveness challenge:", err);
            return {
                ok: false,
                locked: false,
                error: "Unable to reach the WashWise server. Please refresh and try again.",
            };
        }
    }

    /**
     * Captures the active webcam frame in true real-world orientation onto a
     * hidden canvas and writes the JPEG Base64 data URL to a form input.
     */
    function captureFrame(canvas, videoElement, hiddenInput) {
        if (!canvas || !videoElement || !hiddenInput) return false;
        if (!videoElement.videoWidth || !videoElement.videoHeight) return false;

        canvas.width = videoElement.videoWidth;
        canvas.height = videoElement.videoHeight;
        const ctx = canvas.getContext("2d");
        ctx.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
        hiddenInput.value = canvas.toDataURL("image/jpeg", 0.92);
        return true;
    }

    /**
     * Updates the biometric instruction banner text, color theme, and oval guide stroke.
     */
    function setBannerTheme(bannerEl, ovalEl, theme, message) {
        if (!bannerEl) return;
        bannerEl.textContent = message;

        const palettes = {
            info: {
                bg: "rgba(42, 157, 143, 0.14)",
                text: "#1e3a3a",
                border: "rgba(42, 157, 143, 0.4)",
                stroke: "rgba(42, 157, 143, 0.95)",
            },
            warning: {
                bg: "rgba(245, 158, 11, 0.16)",
                text: "#92400e",
                border: "rgba(245, 158, 11, 0.45)",
                stroke: "rgba(245, 158, 11, 0.95)",
            },
            success: {
                bg: "rgba(16, 185, 129, 0.18)",
                text: "#0b7a57",
                border: "rgba(16, 185, 129, 0.45)",
                stroke: "rgba(16, 185, 129, 0.95)",
            },
            danger: {
                bg: "rgba(239, 68, 68, 0.15)",
                text: "#c0392b",
                border: "rgba(239, 68, 68, 0.4)",
                stroke: "rgba(239, 68, 68, 0.95)",
            },
        };

        const active = palettes[theme] || palettes.info;
        bannerEl.style.backgroundColor = active.bg;
        bannerEl.style.color = active.text;
        bannerEl.style.borderColor = active.border;

        if (ovalEl) {
            ovalEl.setAttribute("stroke", active.stroke);
        }
    }

    /**
     * Releases active webcam streams when the user navigates away or closes the tab.
     */
    window.addEventListener("pagehide", () => {
        if (typeof FaceLiveness !== "undefined") {
            FaceLiveness.stop();
        }
    });

    initPasswordToggles();

    // =========================================================================
    // 1. PASSWORD STRENGTH & CONFIRMATION MATCHING (SIGN-UP PAGE)
    // =========================================================================
    const regPassword = document.getElementById("regPassword");
    const regConfirmPassword = document.getElementById("regConfirmPassword");
    const pwdStrengthWrap = document.getElementById("pwdStrengthWrap");
    const pwdBar1 = document.getElementById("pwdBar1");
    const pwdBar2 = document.getElementById("pwdBar2");
    const pwdBar3 = document.getElementById("pwdBar3");
    const pwdStrengthText = document.getElementById("pwdStrengthText");
    const pwdMatchText = document.getElementById("pwdMatchText");

    /**
     * Evaluates whether the confirmation password matches the primary password
     * and updates both native HTML5 validity and visual status feedback.
     */
    function validatePasswordMatch() {
        if (!regPassword || !regConfirmPassword) return true;

        const pwd = regPassword.value;
        const confirmPwd = regConfirmPassword.value;

        // Defer empty-field enforcement to native HTML5 required attributes
        if (!pwd && !confirmPwd) {
            regConfirmPassword.setCustomValidity("");
            if (pwdMatchText) {
                pwdMatchText.hidden = true;
                pwdMatchText.textContent = "";
            }
            return false;
        }

        if (!confirmPwd) {
            regConfirmPassword.setCustomValidity("Please confirm your password.");
            if (pwdMatchText) {
                pwdMatchText.hidden = false;
                pwdMatchText.textContent = "Please confirm your password";
                pwdMatchText.style.color = "#d97706";
            }
            return false;
        }

        if (pwd !== confirmPwd) {
            regConfirmPassword.setCustomValidity("Passwords do not match.");
            if (pwdMatchText) {
                pwdMatchText.hidden = false;
                pwdMatchText.textContent = "Passwords do not match";
                pwdMatchText.style.color = "#dc2626";
            }
            return false;
        }

        regConfirmPassword.setCustomValidity("");
        if (pwdMatchText) {
            pwdMatchText.hidden = false;
            pwdMatchText.textContent = "Passwords match";
            pwdMatchText.style.color = "#059669";
        }
        return true;
    }

    if (regPassword && pwdStrengthWrap) {
        regPassword.addEventListener("input", () => {
            const val = regPassword.value;
            validatePasswordMatch();

            if (!val) {
                pwdStrengthWrap.hidden = true;
                return;
            }
            pwdStrengthWrap.hidden = false;

            pwdBar1.className = "pwd-bar";
            pwdBar2.className = "pwd-bar";
            pwdBar3.className = "pwd-bar";

            let score = 0;
            if (val.length >= 8) score++;
            if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score++;
            if (/[0-9]/.test(val) || /[^A-Za-z0-9]/.test(val)) score++;

            if (val.length < 8) {
                pwdBar1.classList.add("weak");
                pwdStrengthText.textContent = "Too short (8+ chars)";
                pwdStrengthText.style.color = "#dc2626";
            } else if (score === 1) {
                pwdBar1.classList.add("medium");
                pwdBar2.classList.add("medium");
                pwdStrengthText.textContent = "Fair password";
                pwdStrengthText.style.color = "#d97706";
            } else if (score === 2) {
                pwdBar1.classList.add("medium");
                pwdBar2.classList.add("medium");
                pwdStrengthText.textContent = "Good password";
                pwdStrengthText.style.color = "#2a9d8f";
            } else {
                pwdBar1.classList.add("strong");
                pwdBar2.classList.add("strong");
                pwdBar3.classList.add("strong");
                pwdStrengthText.textContent = "Strong password";
                pwdStrengthText.style.color = "#059669";
            }
        });
    }

    if (regConfirmPassword) {
        regConfirmPassword.addEventListener("input", validatePasswordMatch);
    }

    // =========================================================================
    // 2. SIGN IN PAGE LOGIC (CREDENTIAL SUBMIT GUARD & FACE ID CHALLENGE)
    // =========================================================================
    const passwordLoginForm = document.getElementById("passwordLoginForm");
    const loginBtn = document.getElementById("loginBtn");

    if (passwordLoginForm && loginBtn) {
        passwordLoginForm.addEventListener("submit", () => {
            loginBtn.disabled = true;
        });
    }

    const loginVideo = document.getElementById("loginVideo");
    if (loginVideo) {
        const loginBioModal = document.getElementById("loginBioModal");
        const closeLoginModalBtn = document.getElementById("closeLoginModalBtn");
        const retryLoginScanBtn = document.getElementById("retryLoginScanBtn");
        const loginCanvas = document.getElementById("loginCanvas");
        const faceLoginFrame1 = document.getElementById("faceLoginFrame1");
        const faceLoginFrame2 = document.getElementById("faceLoginFrame2");
        const loginLivenessToken = document.getElementById("loginLivenessToken");
        const startLoginCamBtn = document.getElementById("startLoginCamBtn");
        const loginCamMessage = document.getElementById("loginCamMessage");
        const loginGuideOval = document.getElementById("loginGuideOval");
        const loginStepPill1 = document.getElementById("loginStepPill1");
        const loginStepPill2 = document.getElementById("loginStepPill2");
        const faceLoginForm = document.getElementById("faceLoginForm");

        let loginSubmitting = false;

        const closeLoginModal = () => {
            if (typeof FaceLiveness !== "undefined") FaceLiveness.stop();
            if (loginBioModal) {
                loginBioModal.classList.remove("active");
                loginBioModal.setAttribute("aria-hidden", "true");
            }
        };

        const beginLoginChallenge = async () => {
            if (loginSubmitting) return;
            if (startLoginCamBtn && startLoginCamBtn.disabled) return;

            if (loginBioModal) {
                loginBioModal.classList.add("active");
                loginBioModal.setAttribute("aria-hidden", "false");
            }
            if (retryLoginScanBtn) retryLoginScanBtn.style.display = "none";
            loginVideo.style.display = "block";

            if (faceLoginFrame1) faceLoginFrame1.value = "";
            if (faceLoginFrame2) faceLoginFrame2.value = "";
            if (loginLivenessToken) loginLivenessToken.value = "";

            if (loginStepPill1) loginStepPill1.className = "bio-pill active";
            if (loginStepPill2) loginStepPill2.className = "bio-pill";

            setBannerTheme(loginCamMessage, loginGuideOval, "info", "Preparing secure challenge...");

            const challengeRes = await fetchLivenessChallenge("login");
            if (!challengeRes.ok) {
                setBannerTheme(loginCamMessage, loginGuideOval, "danger", challengeRes.error);
                if (challengeRes.locked && startLoginCamBtn) {
                    startLoginCamBtn.disabled = true;
                } else if (retryLoginScanBtn) {
                    retryLoginScanBtn.style.display = "inline-flex";
                }
                return;
            }

            const direction = challengeRes.data.direction === "RIGHT" ? "RIGHT" : "LEFT";
            if (loginLivenessToken) loginLivenessToken.value = challengeRes.data.token;

            const turnPrompt =
                direction === "LEFT"
                    ? "Turn your head slowly to the LEFT"
                    : "Turn your head slowly to the RIGHT";

            setBannerTheme(loginCamMessage, loginGuideOval, "info", "Starting camera...");
            let step = 1;
            let blinkCompletedAt = null;

            FaceLiveness.init(
                "loginVideo",
                (status, data) => {
                    if (loginSubmitting) return;

                    if (status === "NO_FACE") {
                        blinkCompletedAt = null;
                        setBannerTheme(
                            loginCamMessage,
                            loginGuideOval,
                            "danger",
                            "Place your face inside the oval"
                        );
                        return;
                    }

                    if (status === "MULTIPLE_FACES") {
                        blinkCompletedAt = null;
                        setBannerTheme(
                            loginCamMessage,
                            loginGuideOval,
                            "danger",
                            "Multiple faces detected. Ensure only you are in front of the camera."
                        );
                        return;
                    }

                    if (status === "TRACKING") {
                        const { yaw, blinkCount, isEyeOpen } = data;

                        if (step === 1) {
                            setBannerTheme(loginCamMessage, loginGuideOval, "info", turnPrompt);

                            const turnedLeft = direction === "LEFT" && yaw > 1.30;
                            const turnedRight = direction === "RIGHT" && yaw < 0.70;

                            if (turnedLeft || turnedRight) {
                                if (captureFrame(loginCanvas, loginVideo, faceLoginFrame1)) {
                                    FaceLiveness.resetBlinks();
                                    step = 2;
                                    if (loginStepPill1) loginStepPill1.className = "bio-pill done";
                                    if (loginStepPill2) loginStepPill2.className = "bio-pill active";
                                }
                            }
                        } else if (step === 2) {
                            if (yaw <= 0.75 || yaw >= 1.25) {
                                setBannerTheme(
                                    loginCamMessage,
                                    loginGuideOval,
                                    "warning",
                                    "Now look straight at the camera"
                                );
                                blinkCompletedAt = null;
                                return;
                            }

                            if (blinkCount < 2) {
                                const remainingBlinks = Math.max(0, 2 - blinkCount);
                                setBannerTheme(
                                    loginCamMessage,
                                    loginGuideOval,
                                    "warning",
                                    remainingBlinks === 2
                                        ? "Look straight and blink twice"
                                        : "Great! Blink one more time"
                                );
                            } else {
                                if (!blinkCompletedAt) {
                                    blinkCompletedAt = performance.now();
                                }
                                setBannerTheme(loginCamMessage, loginGuideOval, "success", "Hold still...");

                                if (performance.now() - blinkCompletedAt >= 350 && isEyeOpen) {
                                    if (captureFrame(loginCanvas, loginVideo, faceLoginFrame2)) {
                                        step = 3;
                                        loginSubmitting = true;
                                        if (loginStepPill2) loginStepPill2.className = "bio-pill done";
                                        setBannerTheme(
                                            loginCamMessage,
                                            loginGuideOval,
                                            "success",
                                            "Verified! Signing you in..."
                                        );
                                        FaceLiveness.stop();

                                        setTimeout(() => {
                                            if (faceLoginForm) faceLoginForm.submit();
                                        }, 250);
                                    }
                                }
                            }
                        }
                    }
                },
                (errorMsg) => {
                    setBannerTheme(loginCamMessage, loginGuideOval, "danger", errorMsg);
                    if (retryLoginScanBtn) retryLoginScanBtn.style.display = "inline-flex";
                }
            );
        };

        if (startLoginCamBtn) startLoginCamBtn.addEventListener("click", beginLoginChallenge);
        if (retryLoginScanBtn) retryLoginScanBtn.addEventListener("click", beginLoginChallenge);
        if (closeLoginModalBtn) closeLoginModalBtn.addEventListener("click", closeLoginModal);

        if (loginBioModal) {
            loginBioModal.addEventListener("click", (e) => {
                if (e.target === loginBioModal) closeLoginModal();
            });
        }
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && loginBioModal && loginBioModal.classList.contains("active")) {
                closeLoginModal();
            }
        });
    }

    // =========================================================================
    // 3. SIGN UP PAGE LOGIC (2-STEP WIZARD & 3-ANGLE BIOMETRIC ENROLLMENT)
    // =========================================================================
    const step1 = document.getElementById("step1");
    if (step1) {
        const step2 = document.getElementById("step2");
        const dot1 = document.getElementById("dot1");
        const dot2 = document.getElementById("dot2");
        const nextBtn = document.getElementById("nextBtn");
        const backBtn = document.getElementById("backBtn");
        const registerBtn = document.getElementById("registerBtn");
        const registerForm = document.getElementById("registerForm");

        const registerBioModal = document.getElementById("registerBioModal");
        const closeRegModalBtn = document.getElementById("closeRegModalBtn");
        const retryRegScanBtn = document.getElementById("retryRegScanBtn");
        const scanStatusCard = document.getElementById("scanStatusCard");
        const scanStatusText = document.getElementById("scanStatusText");
        const regStepPill1 = document.getElementById("regStepPill1");
        const regStepPill2 = document.getElementById("regStepPill2");
        const regStepPill3 = document.getElementById("regStepPill3");

        const video = document.getElementById("videoFeed");
        const canvas = document.getElementById("canvas");
        const startCameraBtn = document.getElementById("startCameraBtn");
        const scanInstruction = document.getElementById("scanInstruction");
        const faceGuideOval = document.getElementById("faceGuideOval");
        const faceFront = document.getElementById("faceFront");
        const faceRight = document.getElementById("faceRight");
        const faceLeft = document.getElementById("faceLeft");
        const regLivenessToken = document.getElementById("regLivenessToken");

        let registerSubmitting = false;

        const closeRegisterModal = () => {
            if (typeof FaceLiveness !== "undefined") FaceLiveness.stop();
            if (registerBioModal) {
                registerBioModal.classList.remove("active");
                registerBioModal.setAttribute("aria-hidden", "true");
            }
        };

        const updateRegPills = (activeIndex) => {
            const pills = [regStepPill1, regStepPill2, regStepPill3];
            pills.forEach((pill, idx) => {
                if (!pill) return;
                if (idx < activeIndex) pill.className = "bio-pill done";
                else if (idx === activeIndex) pill.className = "bio-pill active";
                else pill.className = "bio-pill";
            });
        };

        if (nextBtn) {
            nextBtn.addEventListener("click", () => {
                validatePasswordMatch();
                const fields = step1.querySelectorAll("input, select");
                for (const field of fields) {
                    if (!field.checkValidity()) {
                        field.reportValidity();
                        return;
                    }
                }
                step1.classList.remove("active");
                step2.classList.add("active");
                dot1.classList.remove("active");
                dot2.classList.add("active");
            });
        }

        if (backBtn) {
            backBtn.addEventListener("click", () => {
                closeRegisterModal();
                step2.classList.remove("active");
                step1.classList.add("active");
                dot2.classList.remove("active");
                dot1.classList.add("active");
            });
        }

        if (closeRegModalBtn) {
            closeRegModalBtn.addEventListener("click", closeRegisterModal);
        }
        if (registerBioModal) {
            registerBioModal.addEventListener("click", (e) => {
                if (e.target === registerBioModal) closeRegisterModal();
            });
        }
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && registerBioModal && registerBioModal.classList.contains("active")) {
                closeRegisterModal();
            }
        });

        if (registerForm) {
            registerForm.addEventListener("submit", (e) => {
                if (registerSubmitting) {
                    e.preventDefault();
                    return;
                }

                const missingFrames =
                    !faceFront.value ||
                    !faceRight.value ||
                    !faceLeft.value ||
                    (regLivenessToken && !regLivenessToken.value);

                if (missingFrames) {
                    e.preventDefault();
                    if (scanStatusText) {
                        scanStatusText.textContent = "Please complete all 3 face scan steps first!";
                        scanStatusText.style.color = "#c0392b";
                    }
                    return;
                }

                registerSubmitting = true;
                if (registerBtn) {
                    registerBtn.disabled = true;
                    registerBtn.textContent = "Verifying...";
                }
            });
        }

        const beginRegisterScan = async () => {
            if (registerBioModal) {
                registerBioModal.classList.add("active");
                registerBioModal.setAttribute("aria-hidden", "false");
            }
            if (retryRegScanBtn) retryRegScanBtn.style.display = "none";
            if (video) video.style.display = "block";

            faceFront.value = "";
            faceRight.value = "";
            faceLeft.value = "";
            if (regLivenessToken) regLivenessToken.value = "";

            if (scanStatusCard) scanStatusCard.classList.remove("verified");
            if (scanStatusText) {
                scanStatusText.textContent = "Scanning your face (0/3 completed)";
                scanStatusText.style.color = "#1e3a3a";
            }
            if (registerBtn) registerBtn.disabled = true;

            updateRegPills(0);
            setBannerTheme(scanInstruction, faceGuideOval, "info", "Preparing secure challenge...");

            const challengeRes = await fetchLivenessChallenge("register");
            if (!challengeRes.ok) {
                setBannerTheme(scanInstruction, faceGuideOval, "danger", challengeRes.error);
                if (retryRegScanBtn) retryRegScanBtn.style.display = "inline-flex";
                return;
            }

            if (regLivenessToken) regLivenessToken.value = challengeRes.data.token;
            const randomSequence =
                Array.isArray(challengeRes.data.sequence) && challengeRes.data.sequence.length === 3
                    ? challengeRes.data.sequence
                    : ["FRONT", "RIGHT", "LEFT"];

            let currentStepIndex = 0;
            let currentScanState = randomSequence[0];
            let frontBlinkDoneAt = null;
            let scanCompleted = false;

            const getInstruction = (state) => {
                if (state === "FRONT") return "Look straight at the camera and blink";
                if (state === "RIGHT") return "Turn your head slowly to the RIGHT";
                if (state === "LEFT") return "Turn your head slowly to the LEFT";
                return "Follow the instructions on screen";
            };

            setBannerTheme(scanInstruction, faceGuideOval, "info", "Starting camera...");

            FaceLiveness.init(
                "videoFeed",
                (status, data) => {
                    if (scanCompleted) return;

                    if (status === "NO_FACE") {
                        frontBlinkDoneAt = null;
                        setBannerTheme(
                            scanInstruction,
                            faceGuideOval,
                            "danger",
                            "Place your face inside the oval"
                        );
                        return;
                    }

                    if (status === "MULTIPLE_FACES") {
                        frontBlinkDoneAt = null;
                        setBannerTheme(
                            scanInstruction,
                            faceGuideOval,
                            "danger",
                            "Multiple faces detected. Ensure only you are in front of the camera."
                        );
                        return;
                    }

                    if (status === "TRACKING") {
                        const { yaw, blinkCount, isEyeOpen } = data;

                        if (currentScanState === "FRONT") {
                            const isCentered = yaw > 0.75 && yaw < 1.25;
                            if (!isCentered) {
                                frontBlinkDoneAt = null;
                                setBannerTheme(
                                    scanInstruction,
                                    faceGuideOval,
                                    "warning",
                                    "Look straight at the camera"
                                );
                            } else if (blinkCount >= 1) {
                                if (!frontBlinkDoneAt) {
                                    frontBlinkDoneAt = performance.now();
                                }
                                setBannerTheme(scanInstruction, faceGuideOval, "success", "Hold still...");

                                if (performance.now() - frontBlinkDoneAt >= 300 && isEyeOpen) {
                                    if (captureFrame(canvas, video, faceFront)) {
                                        currentStepIndex++;
                                        frontBlinkDoneAt = null;
                                        FaceLiveness.resetBlinks();
                                        updateRegPills(currentStepIndex);
                                    }
                                }
                            } else {
                                setBannerTheme(
                                    scanInstruction,
                                    faceGuideOval,
                                    "info",
                                    getInstruction("FRONT")
                                );
                            }
                        } else if (currentScanState === "LEFT") {
                            setBannerTheme(scanInstruction, faceGuideOval, "info", getInstruction("LEFT"));
                            if (yaw > 1.30 && captureFrame(canvas, video, faceLeft)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                                updateRegPills(currentStepIndex);
                            }
                        } else if (currentScanState === "RIGHT") {
                            setBannerTheme(scanInstruction, faceGuideOval, "info", getInstruction("RIGHT"));
                            if (yaw < 0.70 && captureFrame(canvas, video, faceRight)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                                updateRegPills(currentStepIndex);
                            }
                        }

                        if (currentStepIndex >= randomSequence.length) {
                            scanCompleted = true;
                            setBannerTheme(scanInstruction, faceGuideOval, "success", "Face scan complete!");
                            FaceLiveness.stop();

                            if (scanStatusCard) scanStatusCard.classList.add("verified");
                            if (scanStatusText) {
                                scanStatusText.textContent = "Face scan complete (3/3 verified)";
                                scanStatusText.style.color = "#0b7a57";
                            }
                            if (startCameraBtn) startCameraBtn.textContent = "Scan Face Again";
                            if (registerBtn) registerBtn.disabled = false;

                            setTimeout(() => {
                                closeRegisterModal();
                            }, 550);
                        } else if (currentScanState !== randomSequence[currentStepIndex]) {
                            currentScanState = randomSequence[currentStepIndex];
                            frontBlinkDoneAt = null;
                            FaceLiveness.resetBlinks();
                            if (scanStatusText) {
                                scanStatusText.textContent = `Scanning your face (${currentStepIndex}/3 completed)`;
                            }
                            setBannerTheme(
                                scanInstruction,
                                faceGuideOval,
                                "info",
                                getInstruction(currentScanState)
                            );
                        }
                    }
                },
                (errorMsg) => {
                    setBannerTheme(scanInstruction, faceGuideOval, "danger", errorMsg);
                    if (retryRegScanBtn) retryRegScanBtn.style.display = "inline-flex";
                }
            );
        };

        if (startCameraBtn) startCameraBtn.addEventListener("click", beginRegisterScan);
        if (retryRegScanBtn) retryRegScanBtn.addEventListener("click", beginRegisterScan);
    }
});