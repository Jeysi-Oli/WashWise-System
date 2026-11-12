/* ==========================================================================
   WASHWISE - AUTHENTICATION FRONTEND CONTROLLER
   Manages dynamic liveness challenges, consistent Yaw direction checks,
   post-blink frame stabilization (anti-motion blur), and wizard validation.
   ========================================================================== */

document.addEventListener("DOMContentLoaded", () => {

    /**
     * Captures the current video frame onto a hidden canvas (mirrored horizontally
     * to match the user's preview) and writes the JPEG Base64 data URL into a hidden input.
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

    // =========================================================================
    // 1. LOGIN PAGE LOGIC (RANDOMIZED CHALLENGE-RESPONSE FACE ID)
    // =========================================================================
    const loginVideo = document.getElementById('loginVideo');
    if (loginVideo) {
        const loginCanvas = document.getElementById('loginCanvas');
        const faceLoginFrame1 = document.getElementById('faceLoginFrame1');
        const faceLoginFrame2 = document.getElementById('faceLoginFrame2');
        const startLoginCamBtn = document.getElementById('startLoginCamBtn');
        const captureLoginBtn = document.getElementById('captureLoginBtn');
        const loginCamWrapper = document.getElementById('loginCamWrapper');
        const loginCamMessage = document.getElementById('loginCamMessage');
        const faceLoginForm = document.getElementById('faceLoginForm');

        const beginLoginChallenge = () => {
            startLoginCamBtn.style.display = 'none';
            if (captureLoginBtn) captureLoginBtn.style.display = 'none';
            loginCamWrapper.style.display = 'block';
            loginVideo.style.display = 'block';

            const challenges = [
                { action: 'LEFT', text: "Step 1: Slowly turn your head to the LEFT." },
                { action: 'RIGHT', text: "Step 1: Slowly turn your head to the RIGHT." }
            ];
            const currentChallenge = challenges[Math.floor(Math.random() * challenges.length)];

            loginCamMessage.textContent = "Initializing camera...";
            loginCamMessage.style.color = '#2563eb';
            let step = 1;
            let blinkCompletedAt = null; // Timestamp for 350ms post-blink stabilization

            FaceLiveness.init(
                'loginVideo',
                (status, data) => {
                    if (status === 'NO_FACE') {
                        loginCamMessage.textContent = "No face detected. Please center your face in the oval.";
                        loginCamMessage.style.color = '#ef4444';
                        return;
                    }

                    if (status === 'TRACKING') {
                        const { ear, yaw, blinkCount } = data;

                        if (step === 1) {
                            loginCamMessage.textContent = currentChallenge.text;
                            loginCamMessage.style.color = '#2563eb';

                            // Standardized Yaw thresholds: Physical LEFT > 1.30, Physical RIGHT < 0.70
                            const turnedLeft = (currentChallenge.action === 'LEFT' && yaw > 1.30);
                            const turnedRight = (currentChallenge.action === 'RIGHT' && yaw < 0.70);

                            if (turnedLeft || turnedRight) {
                                if (captureFrame(loginCanvas, loginVideo, faceLoginFrame1)) {
                                    FaceLiveness.resetBlinks();
                                    step = 2;
                                }
                            }
                        } else if (step === 2) {
                            // Only count blinks when the user has returned their head toward the center
                            if (yaw <= 0.75 || yaw >= 1.25) {
                                loginCamMessage.textContent = "Step 2: Now face STRAIGHT at the camera.";
                                loginCamMessage.style.color = '#f59e0b';
                                blinkCompletedAt = null;
                                return;
                            }

                            if (blinkCount < 2) {
                                const remainingBlinks = Math.max(0, 2 - blinkCount);
                                loginCamMessage.textContent = `Step 2: Keep looking straight and BLINK TWICE (${remainingBlinks} left).`;
                                loginCamMessage.style.color = '#f59e0b';
                            } else {
                                // Wait 350ms after the 2nd blink with eyes fully open (ear > 0.29)
                                // so motion blur disappears and eyelids are completely open
                                if (!blinkCompletedAt) {
                                    blinkCompletedAt = performance.now();
                                }
                                loginCamMessage.textContent = "Hold still... Capturing clear scan...";
                                loginCamMessage.style.color = '#10b981';

                                if (performance.now() - blinkCompletedAt >= 350 && ear > 0.29) {
                                    if (captureFrame(loginCanvas, loginVideo, faceLoginFrame2)) {
                                        step = 3; // Lock state to prevent duplicate submissions
                                        loginCamMessage.textContent = "Scan Complete! Authenticating...";
                                        FaceLiveness.stop();
                                        loginVideo.style.display = 'none';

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
                    loginCamMessage.textContent = errorMsg;
                    loginCamMessage.style.color = '#ef4444';
                    startLoginCamBtn.style.display = 'block';
                    startLoginCamBtn.textContent = "Retry Face ID";
                }
            );
        };

        startLoginCamBtn.addEventListener('click', beginLoginChallenge);
        if (captureLoginBtn) {
            captureLoginBtn.addEventListener('click', beginLoginChallenge);
        }
    }

    // =========================================================================
    // 2. REGISTER PAGE LOGIC (2-STEP WIZARD & 3-ANGLE E-KYC SCAN)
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

        const video = document.getElementById('videoFeed');
        const canvas = document.getElementById('canvas');
        const startCameraBtn = document.getElementById('startCameraBtn');
        const scanInstruction = document.getElementById('scanInstruction');
        const faceGuideOval = document.getElementById('faceGuideOval');
        const faceFront = document.getElementById('faceFront');
        const faceRight = document.getElementById('faceRight');
        const faceLeft = document.getElementById('faceLeft');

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
            if (typeof FaceLiveness !== 'undefined') FaceLiveness.stop();
            startCameraBtn.style.display = 'block';
            startCameraBtn.textContent = "Restart Biometric Scan";
            step2.classList.remove('active');
            step1.classList.add('active');
            dot2.classList.remove('active');
            dot1.classList.add('active');
        });

        // Guard against form submission if all 3 angles have not been captured yet
        if (registerForm) {
            registerForm.addEventListener('submit', (e) => {
                if (!faceFront.value || !faceRight.value || !faceLeft.value) {
                    e.preventDefault();
                    scanInstruction.textContent = "Please complete the 3-angle biometric face scan before submitting.";
                    scanInstruction.style.color = '#ef4444';
                }
            });
        }

        startCameraBtn.addEventListener('click', () => {
            startCameraBtn.style.display = 'none';
            video.style.display = 'block';

            faceFront.value = '';
            faceRight.value = '';
            faceLeft.value = '';
            if (registerBtn) {
                registerBtn.disabled = true;
                registerBtn.style.opacity = '0.5';
                registerBtn.style.pointerEvents = 'none';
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
                if (state === 'FRONT') return "Look STRAIGHT at the camera and BLINK.";
                if (state === 'RIGHT') return "Slowly turn your head to the RIGHT.";
                if (state === 'LEFT') return "Slowly turn your head to the LEFT.";
            };

            scanInstruction.textContent = `Step 1 of 3: ${getInstruction(currentScanState)}`;
            scanInstruction.style.color = '#2563eb';
            faceGuideOval.setAttribute('stroke', 'rgba(37, 99, 235, 0.8)');

            FaceLiveness.init(
                'videoFeed',
                (status, data) => {
                    if (status === 'NO_FACE') {
                        scanInstruction.textContent = "Face lost! Please align your face inside the oval guide.";
                        scanInstruction.style.color = '#ef4444';
                        return;
                    }

                    if (status === 'TRACKING') {
                        const { ear, yaw, blinkCount } = data;
                        scanInstruction.textContent = `Step ${currentStepIndex + 1} of 3: ${getInstruction(currentScanState)}`;
                        scanInstruction.style.color = '#2563eb';

                        if (currentScanState === 'FRONT') {
                            if (blinkCount >= 1 && yaw > 0.75 && yaw < 1.25) {
                                if (!frontBlinkDoneAt) {
                                    frontBlinkDoneAt = performance.now();
                                }
                                scanInstruction.textContent = "Hold still... Capturing front angle...";
                                scanInstruction.style.color = '#10b981';

                                // Wait 300ms after blinking with eyes open (ear > 0.29) for a crisp frontal template
                                if (performance.now() - frontBlinkDoneAt >= 300 && ear > 0.29) {
                                    if (captureFrame(canvas, video, faceFront)) {
                                        currentStepIndex++;
                                        frontBlinkDoneAt = null;
                                        FaceLiveness.resetBlinks();
                                    }
                                }
                            }
                        } else if (currentScanState === 'LEFT' && yaw > 1.30) {
                            if (captureFrame(canvas, video, faceLeft)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                            }
                        } else if (currentScanState === 'RIGHT' && yaw < 0.70) {
                            if (captureFrame(canvas, video, faceRight)) {
                                currentStepIndex++;
                                FaceLiveness.resetBlinks();
                            }
                        }

                        if (currentStepIndex >= randomSequence.length) {
                            scanInstruction.textContent = "Scan Complete! Please upload your Valid ID and submit.";
                            scanInstruction.style.color = '#10b981';
                            faceGuideOval.setAttribute('stroke', '#10b981');
                            FaceLiveness.stop();
                            video.style.display = 'none';

                            if (registerBtn) {
                                registerBtn.disabled = false;
                                registerBtn.style.opacity = '1';
                                registerBtn.style.pointerEvents = 'auto';
                            }
                        } else if (currentScanState !== randomSequence[currentStepIndex]) {
                            currentScanState = randomSequence[currentStepIndex];
                            frontBlinkDoneAt = null;
                            FaceLiveness.resetBlinks();
                            scanInstruction.textContent = `Step ${currentStepIndex + 1} of 3: ${getInstruction(currentScanState)}`;
                            scanInstruction.style.color = '#2563eb';
                        }
                    }
                },
                (errorMsg) => {
                    scanInstruction.textContent = errorMsg;
                    scanInstruction.style.color = '#ef4444';
                    startCameraBtn.style.display = 'block';
                    startCameraBtn.textContent = "Retry Scan";
                }
            );
        });
    }
});