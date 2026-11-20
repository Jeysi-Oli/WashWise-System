/* ==========================================================================
   MODULE: app/static/js/face_modal.js
   DESCRIPTION: External controller for the reusable _face_modal.html webcam
                capture component. Manages camera permissions, hardware
                disconnect handling, JPEG frame capture, and stream cleanup.
   ========================================================================== */

(() => {
    /**
     * Binds modal controls and data-face-target-input triggers once the DOM is ready.
     */
    function initFaceModal() {
        const modal = document.getElementById("faceScanModal");
        if (!modal || modal.dataset.initialized === "true") return;
        modal.dataset.initialized = "true";

        const video = document.getElementById("faceVideo");
        const canvas = document.getElementById("faceCanvas");
        const statusEl = document.getElementById("faceStatus");
        const captureBtn = document.getElementById("faceCaptureBtn");
        const cancelBtn = document.getElementById("faceCancelBtn");
        const closeBtn = document.getElementById("faceModalClose");
        const titleEl = document.getElementById("faceModalTitle");

        let activeStream = null;
        let targetInputId = null;
        let targetFormId = null;
        let activeSessionId = 0;

        /**
         * Updates the modal status message element safely.
         */
        function setStatus(message) {
            if (statusEl) statusEl.textContent = message;
        }

        /**
         * Stops all active webcam media tracks and clears the video source.
         */
        function stopStream() {
            activeSessionId++;
            if (activeStream) {
                activeStream.getTracks().forEach((track) => {
                    track.onended = null;
                    track.stop();
                });
                activeStream = null;
            }
            if (video) {
                video.onloadedmetadata = null;
                video.srcObject = null;
            }
        }

        /**
         * Hides the modal, resets capture state, and releases webcam hardware.
         */
        function closeModal() {
            stopStream();
            modal.hidden = true;
            if (captureBtn) captureBtn.disabled = true;
        }

        /**
         * Opens the modal and initializes the user-facing webcam stream.
         */
        async function openModal(inputId, formId, title) {
            stopStream();

            const sessionId = activeSessionId;
            targetInputId = inputId;
            targetFormId = formId || null;

            if (titleEl) titleEl.textContent = title || "Face Scan";
            if (captureBtn) captureBtn.disabled = true;

            modal.hidden = false;
            setStatus("Requesting camera access...");

            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                setStatus("Webcam access is not supported in this browser context.");
                return;
            }

            try {
                const stream = await navigator.mediaDevices.getUserMedia({
                    video: {
                        facingMode: "user",
                        width: { ideal: 640 },
                        height: { ideal: 480 },
                    },
                    audio: false,
                });

                // Abort and release stream if the modal was closed while awaiting permissions
                if (modal.hidden || sessionId !== activeSessionId) {
                    stream.getTracks().forEach((track) => track.stop());
                    return;
                }

                activeStream = stream;

                const videoTrack = stream.getVideoTracks()[0];
                if (videoTrack) {
                    videoTrack.onended = () => {
                        if (sessionId !== activeSessionId) return;
                        stopStream();
                        if (captureBtn) captureBtn.disabled = true;
                        setStatus("Camera disconnected unexpectedly. Please reconnect and try again.");
                    };
                }

                if (video) {
                    video.onloadedmetadata = () => {
                        if (sessionId !== activeSessionId) return;
                        if (captureBtn) captureBtn.disabled = false;
                        setStatus("Position your face within the frame, then click Capture.");
                    };
                    video.srcObject = stream;
                    await video.play().catch(() => {});

                    if (video.videoWidth > 0 && video.videoHeight > 0 && captureBtn) {
                        captureBtn.disabled = false;
                        setStatus("Position your face within the frame, then click Capture.");
                    }
                }
            } catch (err) {
                if (sessionId !== activeSessionId) return;
                stopStream();
                console.error("[FaceModal] Camera initialization failed:", err);
                setStatus("Camera access denied. Check browser permissions or ensure no other app is using it.");
                if (captureBtn) captureBtn.disabled = true;
            }
        }

        /**
         * Captures the current webcam frame as a JPEG data URL, writes it to the
         * target hidden input, closes the modal, and submits the linked form if present.
         */
        function captureFrame() {
            if (!video || !canvas || !video.videoWidth || !video.videoHeight) return;

            canvas.width = video.videoWidth;
            canvas.height = video.videoHeight;

            const ctx = canvas.getContext("2d");
            ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

            const dataUrl = canvas.toDataURL("image/jpeg", 0.92);
            const targetInput = targetInputId ? document.getElementById(targetInputId) : null;
            if (targetInput) {
                targetInput.value = dataUrl;
            }

            const formToSubmit = targetFormId ? document.getElementById(targetFormId) : null;
            closeModal();

            if (formToSubmit) {
                formToSubmit.submit();
            }
        }

        // Bind any button or link configured to launch the reusable face modal
        document.querySelectorAll("[data-face-target-input]").forEach((btn) => {
            btn.addEventListener("click", (e) => {
                e.preventDefault();
                openModal(
                    btn.dataset.faceTargetInput,
                    btn.dataset.faceTargetForm || null,
                    btn.dataset.faceTitle || null
                );
            });
        });

        if (cancelBtn) cancelBtn.addEventListener("click", closeModal);
        if (closeBtn) closeBtn.addEventListener("click", closeModal);
        if (captureBtn) captureBtn.addEventListener("click", captureFrame);

        modal.addEventListener("click", (e) => {
            if (e.target === modal) closeModal();
        });

        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && !modal.hidden) closeModal();
        });

        window.addEventListener("pagehide", stopStream);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initFaceModal);
    } else {
        initFaceModal();
    }
})();