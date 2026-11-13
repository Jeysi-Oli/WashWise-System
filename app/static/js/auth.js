/* ==========================================================================
   WASHWISE - AUTHENTICATION, PASSWORD STRENGTH & FACE SCANNER CONTROLLER
   Handles non-strict password strength feedback, dynamic liveness challenges,
   Yaw direction checks, and post-blink stabilization.
   ========================================================================== */

document.addEventListener("DOMContentLoaded", () => {

    // =========================================================================
    // 0. NON-STRICT PASSWORD STRENGTH INDICATOR (Sign-Up Page)
    // =========================================================================
    const regPassword = document.getElementById('regPassword');
    const pwdStrengthWrap = document.getElementById('pwdStrengthWrap');
    const pwdBar1 = document.getElementById('pwdBar1');
    const pwdBar2 = document.getElementById('pwdBar2');
    const pwdBar3 = document.getElementById('pwdBar3');
    const pwdStrengthText = document.getElementById('pwdStrengthText');

    if (regPassword && pwdStrengthWrap) {
        regPassword.addEventListener('input', () => {
            const val = regPassword.value;
            if (!val) {
                pwdStrengthWrap.hidden = true;
                return;
            }
            pwdStrengthWrap.hidden = false;

            // Reset bars
            pwdBar1.className = 'pwd-bar';
            pwdBar2.className = 'pwd-bar';
            pwdBar3.className = 'pwd-bar';

            let score = 0;
            if (val.length >= 8) score++;
            if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score++;
            if (/[0-9]/.test(val) || /[^A-Za-z0-9]/.test(val)) score++;

            if (val.length < 8) {
                pwdBar1.classList.add('weak');
                pwdStrengthText.textContent = 'Too short (8+ chars)';
                pwdStrengthText.style.color = '#dc2626';
            } else if (score === 1) {
                pwdBar1.classList.add('medium');
                pwdBar2.classList.add('medium');
                pwdStrengthText.textContent = 'Fair password';
                pwdStrengthText.style.color = '#d97706';
            } else if (score === 2) {
                pwdBar1.classList.add('medium');
                pwdBar2.classList.add('medium');
                pwdStrengthText.textContent = 'Good password';
                pwdStrengthText.style.color = '#2a9d8f';
            } else {
                pwdBar1.classList.add('strong');
                pwdBar2.classList.add('strong');
                pwdBar3.classList.add('strong');
                pwdStrengthText.textContent = 'Strong password';
                pwdStrengthText.style.color = '#059669';
            }
        });
    }

    /**
     * Captures the current video frame onto a hidden canvas (mirrored horizontally)
     * and writes the JPEG Base64 data URL into a hidden input.
     */
    function captureFrame(canvas, videoElement, hiddenInput) {
        if (!videoElement.videoWidth || !videoElement.videoHeight) return false;
        canvas.width = videoElement.videoWidth;
        canvas.height = videoElement.videoHeight;
        const ctx = canvas.getContext('2d');
        ctx.translate(canvas.width, 0);
        ctx.scale(-1, 1);
        ctx.drawImage(videoElement, 0, 0, canvas.width, canvas.height);
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        hiddenInput.value = canvas.toDataURL('image/jpeg', 0.92);
        return true;
    }

    function setBannerTheme(bannerEl, ovalEl, theme, message) {
        if (!bannerEl) return;
        bannerEl.textContent = message;

        const palettes = {
            info: {
                bg: 'rgba(42, 157, 143, 0.14)',
                text: '#1e3a3a',
                border: 'rgba(42, 157, 143, 0.4)',
                stroke: 'rgba(42, 157, 143, 0.95)'
            },
            warning: {
                bg: 'rgba(245, 158, 11, 0.16)',
                text: '#92400e',
                border: 'rgba(245, 158, 11, 0.45)',
                stroke: 'rgba(245, 158, 11, 0.95)'
            },
            success: {
                bg: 'rgba(16, 185, 129, 0.18)',
                text: '#0b7a57',
                border: 'rgba(16, 185, 129, 0.45)',
                stroke: 'rgba(16, 185, 129, 0.95)'
            },
            danger: {
                bg: 'rgba(239, 68, 68, 0.15)',
                text: '#c0392b',
                border: 'rgba(239, 68, 68, 0.4)',
                stroke: 'rgba(239, 68, 68, 0.95)'
            }
        };

        const active = palettes[theme] || palettes.info;
        bannerEl.style.backgroundColor = active.bg;
        bannerEl.style.color = active.text;
        bannerEl.style.borderColor = active.border;

        if (ovalEl) {
            ovalEl.setAttribute('stroke', active.stroke);
        }
    }

    // =========================================================================
    // 1. SIGN IN PAGE LOGIC (POP-UP MODAL + FACE ID CHALLENGE)
    // =========================================================================
    const loginVideo = document.getElementById('loginVideo');
    if (loginVideo) {
        const loginBioModal = document.getElementById('loginBioModal');
        const closeLoginModalBtn = document.getElementById('closeLoginModalBtn');
        const retryLoginScanBtn = document.getElementById('retryLoginScanBtn');
        const loginCanvas = document.getElementById('loginCanvas');
        const faceLoginFrame1 = document.getElementById('faceLoginFrame1');
        const faceLoginFrame2 = document.getElementById('faceLoginFrame2');
        const startLoginCamBtn = document.getElementById('startLoginCamBtn');
        const loginCamMessage = document.getElementById('loginCamMessage');
        const loginGuideOval = document.getElementById('loginGuideOval');
        const loginStepPill1 = document.getElementById('loginStepPill1');
        const loginStepPill2 = document.getElementById('loginStepPill2');
        const faceLoginForm = document.getElementById('faceLoginForm');

        const closeLoginModal = () => {
            if (typeof FaceLiveness !== 'undefined') FaceLiveness.stop();
            if (loginBioModal) {
                loginBioModal.classList.remove('active');
                loginBioModal.setAttribute('aria-hidden', 'true');
            }
        };

        const beginLoginChallenge = () => {
            if (startLoginCamBtn && startLoginCamBtn.disabled) return;

            if (loginBioModal) {
                loginBioModal.classList.add('active');
                loginBioModal.setAttribute('aria-hidden', 'false');
            }
            if (retryLoginScanBtn) retryLoginScanBtn.style.display = 'none';
            loginVideo.style.display = 'block';

            if (loginStepPill1) loginStepPill1.className = 'bio-pill active';
            if (loginStepPill2) loginStepPill2.className = 'bio-pill';

            const challenges = [
                { action: 'LEFT', text: "Turn your head slowly to the LEFT" },
                { action: 'RIGHT', text: "Turn your head slowly to the RIGHT" }
            ];
            const currentChallenge = challenges[Math.floor(Math.random() * challenges.length)];

            setBannerTheme(loginCamMessage, loginGuideOval, 'info', "Starting camera...");
            let step = 1;
            let blinkCompletedAt = null;

            FaceLiveness.init(
                'loginVideo',
                (status, data) => {
                    if (status === 'NO_FACE') {
                        setBannerTheme(
                            loginCamMessage,
                            loginGuideOval,
                            'danger',
                            "Place your face inside the oval"
                        );
                        return;
                    }

                    if (status === 'TRACKING') {
                        const { ear, yaw, blinkCount } = data;

                        if (step === 1) {
                            setBannerTheme(loginCamMessage, loginGuideOval, 'info', currentChallenge.text);

                            const turnedLeft = (currentChallenge.action === 'LEFT' && yaw > 1.30);
                            const turnedRight = (currentChallenge.action === 'RIGHT' && yaw < 0.70);

                            if (turnedLeft || turnedRight) {
                                if (captureFrame(loginCanvas, loginVideo, faceLoginFrame1)) {
                                    FaceLiveness.resetBlinks();
                                    step = 2;
                                    if (loginStepPill1) loginStepPill1.className = 'bio-pill done';
                                    if (loginStepPill2) loginStepPill2.className = 'bio-pill active';
                                }
                            }
                        } else if (step === 2) {
                            if (yaw <= 0.75 || yaw >= 1.25) {
                                setBannerTheme(
                                    loginCamMessage,
                                    loginGuideOval,
                                    'warning',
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
                                    'warning',
                                    remainingBlinks === 2
                                        ? "Look straight and blink twice"
                                        : "Great! Blink one more time"
                                );
                            } else {
                                if (!blinkCompletedAt) {
                                    blinkCompletedAt = performance.now();
                                }
                                setBannerTheme(
                                    loginCamMessage,
                                    loginGuideOval,
                                    'success',
                                    "Hold still..."
                                );

                                if (performance.now() - blinkCompletedAt >= 350 && ear > 0.29) {
                                    if (captureFrame(loginCanvas, loginVideo, faceLoginFrame2)) {
                                        step = 3;
                                        if (loginStepPill2) loginStepPill2.className = 'bio-pill done';
                                        setBannerTheme(
                                            loginCamMessage,
                                            loginGuideOval,
                                            'success',
                                            "Done! Signing you in..."
                                        );
                                        FaceLiveness.stop();

                                        setTimeout(() => {
                                            faceLoginForm.submit();
                                        }, 300);
                                    }
                                }
                            }
                        }
                    }
                },
                (errorMsg) => {
                    setBannerTheme(loginCamMessage, loginGuideOval, 'danger', errorMsg);
                    if (retryLoginScanBtn) retryLoginScanBtn.style.display = 'inline-flex';
                }
            );
        };

        if (startLoginCamBtn) startLoginCamBtn.addEventListener('click', beginLoginChallenge);
        if (retryLoginScanBtn) retryLoginScanBtn.addEventListener('click', beginLoginChallenge);
        if (closeLoginModalBtn) closeLoginModalBtn.addEventListener('click', closeLoginModal);

        if (loginBioModal) {
            loginBioModal.addEventListener('click', (e) => {
                if (e.target === loginBioModal) closeLoginModal();
            });
        }
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && loginBioModal && loginBioModal.classList.contains('active')) {
                closeLoginModal();
            }
        });
    }

    // =========================================================================
    // 2. SIGN UP PAGE LOGIC (POP-UP 3-STEP FACE SCANNER & WIZARD)
    // =========================================================================
    const step1 = document.getElementById('step1');
    if (step1) {
        const step2 = document.getElementById('step2');
        const dot1 = document.getElementById('dot1');
        const dot2 = document.getElementById('dot2');
        const nextBtn = document.getElementById('nextBtn');
        const backBtn = document.getElementById('backBtn');
        const registerBtn = document.getElementById('registerBtn');
        const registerForm = document.getElementById('registerForm');

        const registerBioModal = document.getElementById('registerBioModal');
        const closeRegModalBtn = document.getElementById('closeRegModalBtn');
        const scanStatusCard = document.getElementById('scanStatusCard');
        const scanStatusText = document.getElementById('scanStatusText');
        const regStepPill1 = document.getElementById('regStepPill1');
        const regStepPill2 = document.getElementById('regStepPill2');
        const regStepPill3 = document.getElementById('regStepPill3');

        const video = document.getElementById('videoFeed');
        const canvas = document.getElementById('canvas');
        const startCameraBtn = document.getElementById('startCameraBtn');
        const scanInstruction = document.getElementById('scanInstruction');
        const faceGuideOval = document.getElementById('faceGuideOval');
        const faceFront = document.getElementById('faceFront');
        const faceRight = document.getElementById('faceRight');
        const faceLeft = document.getElementById('faceLeft');

        const closeRegisterModal = () => {
            if (typeof FaceLiveness !== 'undefined') FaceLiveness.stop();
            if (registerBioModal) {
                registerBioModal.classList.remove('active');
                registerBioModal.setAttribute('aria-hidden', 'true');
            }
        };

        const updateRegPills = (activeIndex) => {
            const pills = [regStepPill1, regStepPill2, regStepPill3];
            pills.forEach((pill, idx) => {
                if (!pill) return;
                if (idx < activeIndex) pill.className = 'bio-pill done';
                else if (idx === activeIndex) pill.className = 'bio-pill active';
                else pill.className = 'bio-pill';
            });
        };

        nextBtn.addEventListener('click', () => {
            const inputs = step1.querySelectorAll('input[required], select[required]');
            let valid = true;
            inputs.forEach(input => {
                if (!input.checkValidity()) {
                    input.reportValidity();
                    valid = false;
                }
            });
            if (valid) {
                step1.classList.remove('active');
                step2.classList.add('active');
                dot1.classList.remove('active');
                dot2.classList.add('active');
            }
        });

        backBtn.addEventListener('click', () => {
            closeRegisterModal();
            step2.classList.remove('active');
            step1.classList.add('active');
            dot2.classList.remove('active');
            dot1.classList.add('active');
        });

        if (closeRegModalBtn) {
            closeRegModalBtn.addEventListener('click', closeRegisterModal);
        }
        if (registerBioModal) {
            registerBioModal.addEventListener('click', (e) => {
                if (e.target === registerBioModal) closeRegisterModal();
            });
        }
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && registerBioModal && registerBioModal.classList.contains('active')) {
                closeRegisterModal();
            }
        });

        if (registerForm) {
            registerForm.addEventListener('submit', (e) => {
                if (!faceFront.value || !faceRight.value || !faceLeft.value) {
                    e.preventDefault();
                    if (scanStatusText) {
                        scanStatusText.textContent = "Please finish the face scan first!";
                        scanStatusText.style.color = '#c0392b';
                    }
                }
            });
        }

        startCameraBtn.addEventListener('click', () => {
            if (registerBioModal) {
                registerBioModal.classList.add('active');
                registerBioModal.setAttribute('aria-hidden', 'false');
            }
            video.style.display = 'block';

            faceFront.value = '';
            faceRight.value = '';
            faceLeft.value = '';
            if (scanStatusCard) scanStatusCard.classList.remove('verified');
            if (scanStatusText) {
                scanStatusText.textContent = "Scanning your face (0/3 completed)";
                scanStatusText.style.color = '#1e3a3a';
            }
            if (registerBtn) {
                registerBtn.disabled = true;
            }

            const sequences = [
                ['FRONT', 'RIGHT', 'LEFT'],
                ['RIGHT', 'FRONT', 'LEFT'],
                ['LEFT', 'FRONT', 'RIGHT']
            ];
            const randomSequence = sequences[Math.floor(Math.random() * sequences.length)];
            let currentStepIndex = 0;
            let currentScanState = randomSequence[0];
            let frontBlinkDoneAt = null;

            const getInstruction = (state) => {
                if (state === 'FRONT') return "Look straight at the camera and blink";
                if (state === 'RIGHT') return "Turn your head slowly to the RIGHT";
                if (state === 'LEFT') return "Turn your head slowly to the LEFT";
            };

            updateRegPills(0);
            setBannerTheme(
                scanInstruction,
                faceGuideOval,
                'info',
                getInstruction(currentScanState)
            );

            FaceLiveness.init(
                'videoFeed',
                (status, data) => {
                    if (status === 'NO_FACE') {
                        setBannerTheme(
                            scanInstruction,
                            faceGuideOval,
                            'danger',
                            "Place your face inside the oval"
                        );
                        return;
                    }

                    if (status === 'TRACKING') {
                        const { ear, yaw, blinkCount } = data;
                        setBannerTheme(
                            scanInstruction,
                            faceGuideOval,
                            'info',
                            getInstruction(currentScanState)
                        );

                        if (currentScanState === 'FRONT') {
                            if (blinkCount >= 1 && yaw > 0.75 && yaw < 1.25) {
                                if (!frontBlinkDoneAt) {
                                    frontBlinkDoneAt = performance.now();
                                }
                                setBannerTheme(
                                    scanInstruction,
                                    faceGuideOval,
                                    'success',
                                    "Hold still..."
                                );

                                if (performance.now() - frontBlinkDoneAt >= 300 && ear > 0.29) {
                                    if (captureFrame(canvas, video, faceFront)) {
                                        currentStepIndex++;
                                        frontBlinkDoneAt = null;
                                        FaceLiveness.resetBlinks();
                                        updateRegPills(currentStepIndex);
                                    }
                                }
                            }
                        } else if (currentScanState === 'LEFT' && yaw > 1.30) {
                            if (captureFrame(canvas, video, faceLeft)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                                updateRegPills(currentStepIndex);
                            }
                        } else if (currentScanState === 'RIGHT' && yaw < 0.70) {
                            if (captureFrame(canvas, video, faceRight)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                                updateRegPills(currentStepIndex);
                            }
                        }

                        if (currentStepIndex >= randomSequence.length) {
                            setBannerTheme(
                                scanInstruction,
                                faceGuideOval,
                                'success',
                                "Face scan complete!"
                            );
                            FaceLiveness.stop();

                            if (scanStatusCard) scanStatusCard.classList.add('verified');
                            if (scanStatusText) {
                                scanStatusText.textContent = "✓ Face scan complete!";
                                scanStatusText.style.color = '#0b7a57';
                            }
                            startCameraBtn.textContent = "Scan Face Again";

                            if (registerBtn) {
                                registerBtn.disabled = false;
                            }

                            setTimeout(() => {
                                closeRegisterModal();
                            }, 600);
                        } else if (currentScanState !== randomSequence[currentStepIndex]) {
                            currentScanState = randomSequence[currentStepIndex];
                            frontBlinkDoneAt = null;
                            FaceLiveness.resetBlinks();
                            setBannerTheme(
                                scanInstruction,
                                faceGuideOval,
                                'info',
                                getInstruction(currentScanState)
                            );
                        }
                    }
                },
                (errorMsg) => {
                    setBannerTheme(scanInstruction, faceGuideOval, 'danger', errorMsg);
                }
            );
        });
    }
});