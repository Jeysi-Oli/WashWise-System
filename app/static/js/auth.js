/* ==========================================================================
   WASHWISE - AUTH PAGES SCRIPT (Round 6)
   --------------------------------------------------------------------------
   Loaded by:  auth/login.html, auth/register.html
   Loaded AFTER common.js.

   Extracted from the inline <script> blocks that used to live in each page.
   Behavior is preserved exactly; every page-specific block first checks
   that its elements exist, so this single file is safe to load on both
   login and register without errors.

   Responsibilities:
     1. Login page:
        - Open camera → show feed
        - Capture → mirror canvas, base64-encode, submit form
     2. Register page:
        - Wizard navigation (step 1 ⇄ step 2)
        - Open camera → show feed
        - Capture → mirror canvas, preview, store base64
        - Guard: block final submit until a photo has been captured
   ========================================================================== */

(function () {
    'use strict';

    document.addEventListener('DOMContentLoaded', function () {
        initLoginPage();
        initRegisterPage();
    });

    /* ======================================================================
       LOGIN PAGE
       ====================================================================== */
    function initLoginPage() {
        const loginVideo         = document.getElementById('loginVideo');
        const loginCanvas        = document.getElementById('loginCanvas');
        const faceLoginInput     = document.getElementById('faceLoginInput');
        const startLoginCameraBtn = document.getElementById('startLoginCameraBtn');
        const captureLoginBtn    = document.getElementById('captureLoginBtn');
        const faceLoginForm      = document.getElementById('faceLoginForm');

        // Only wire up if this is the login page (all six elements present)
        if (!loginVideo || !loginCanvas || !faceLoginInput ||
            !startLoginCameraBtn || !captureLoginBtn || !faceLoginForm) {
            return;
        }

        // ---- Open camera ----
        startLoginCameraBtn.addEventListener('click', async function () {
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ video: true });
                loginVideo.srcObject = stream;
                loginVideo.style.display = 'block';
                startLoginCameraBtn.style.display = 'none';
                captureLoginBtn.style.display = 'flex';
            } catch (err) {
                console.error('Camera initialization failed:', err);
                alert('Cannot access the camera. Please allow camera permissions in your browser.');
            }
        });

        // ---- Capture and submit ----
        captureLoginBtn.addEventListener('click', function () {
            const context = loginCanvas.getContext('2d');

            // Mirror the image so it matches the user's expectation
            context.translate(loginCanvas.width, 0);
            context.scale(-1, 1);
            context.drawImage(loginVideo, 0, 0, loginCanvas.width, loginCanvas.height);
            context.setTransform(1, 0, 0, 1, 0, 0);

            faceLoginInput.value = loginCanvas.toDataURL('image/jpeg');

            // Stop the camera before submitting
            if (loginVideo.srcObject) {
                loginVideo.srcObject.getTracks().forEach(function (track) {
                    track.stop();
                });
            }

            captureLoginBtn.textContent = 'Verifying Face...';
            captureLoginBtn.style.opacity = '0.7';
            captureLoginBtn.style.cursor  = 'wait';

            faceLoginForm.submit();
        });
    }

    /* ======================================================================
       REGISTER PAGE — wizard + biometric
       ====================================================================== */
    function initRegisterPage() {
        const registerForm   = document.getElementById('registerForm');
        const step1          = document.getElementById('step1');
        const step2          = document.getElementById('step2');
        const dot1           = document.getElementById('dot1');
        const dot2           = document.getElementById('dot2');
        const nextBtn        = document.getElementById('nextBtn');
        const backBtn        = document.getElementById('backBtn');
        const registerBtn    = document.getElementById('registerBtn');

        const video          = document.getElementById('videoFeed');
        const canvas         = document.getElementById('canvas');
        const capturedPhoto  = document.getElementById('capturedPhoto');
        const faceImageInput = document.getElementById('faceImageInput');
        const startCameraBtn = document.getElementById('startCameraBtn');
        const captureBtn     = document.getElementById('captureBtn');
        const cameraMessage  = document.getElementById('cameraMessage');

        // Only wire up if this is the register page (all elements present)
        if (!registerForm || !step1 || !step2 || !nextBtn || !backBtn ||
            !registerBtn || !video || !canvas || !faceImageInput ||
            !startCameraBtn || !captureBtn || !cameraMessage) {
            return;
        }

        // ---- Open camera ----
        startCameraBtn.addEventListener('click', async function () {
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ video: true });
                video.srcObject = stream;
                video.style.display = 'block';
                capturedPhoto.style.display = 'none';
                startCameraBtn.style.display = 'none';
                captureBtn.style.display = 'block';
                cameraMessage.textContent = '';
            } catch (err) {
                cameraMessage.style.color = '#ef4444';
                cameraMessage.textContent = 'Cannot access the camera. Please allow camera permissions in your browser.';
                console.error('Camera init failed:', err);
            }
        });

        // ---- Capture ----
        captureBtn.addEventListener('click', function () {
            const context = canvas.getContext('2d');

            // Mirror the image
            context.translate(canvas.width, 0);
            context.scale(-1, 1);
            context.drawImage(video, 0, 0, canvas.width, canvas.height);
            context.setTransform(1, 0, 0, 1, 0, 0);

            const imageData = canvas.toDataURL('image/jpeg');
            faceImageInput.value = imageData;

            capturedPhoto.src = imageData;
            capturedPhoto.style.display = 'block';
            video.style.display = 'none';

            if (video.srcObject) {
                video.srcObject.getTracks().forEach(function (track) {
                    track.stop();
                });
            }

            captureBtn.style.display = 'none';
            startCameraBtn.style.display = 'block';
            startCameraBtn.textContent = 'Retake Photo';

            cameraMessage.style.color = '#10b981';
            cameraMessage.textContent = 'Photo captured successfully! Ready to submit.';
        });

        // ---- Wizard: Step 1 → Step 2 ----
        // Only validate Step 1 fields here (not the whole form), because
        // Step 2's face capture is still empty at this point.
        nextBtn.addEventListener('click', function () {
            const step1Inputs = step1.querySelectorAll('input[required], select[required]');
            let allValid = true;

            step1Inputs.forEach(function (input) {
                if (!input.checkValidity()) {
                    input.reportValidity();
                    allValid = false;
                }
            });

            if (allValid) {
                step1.classList.remove('active');
                step2.classList.add('active');
                dot1.classList.remove('active');
                dot2.classList.add('active');
            }
        });

        // ---- Wizard: Step 2 → Step 1 ----
        backBtn.addEventListener('click', function () {
            step2.classList.remove('active');
            step1.classList.add('active');
            dot2.classList.remove('active');
            dot1.classList.add('active');
        });

        // ---- Submit guard: require face capture before submitting ----
        registerBtn.addEventListener('click', function (e) {
            if (!faceImageInput.value) {
                e.preventDefault();
                cameraMessage.style.color = '#ef4444';
                cameraMessage.textContent = 'Please capture your biometric photo before completing registration.';
                cameraMessage.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
        });
    }
})();