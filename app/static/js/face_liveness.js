/* ==========================================================================
   MODULE: app/static/js/face_liveness.js
   DESCRIPTION: Local MediaPipe Face Mesh wrapper for real-time biometric
                liveness detection. Computes adaptive Eye Aspect Ratio (EAR)
                for blink detection, horizontal Nose-to-Cheek ratios for Head
                Yaw estimation, multi-face detection, and safe webcam cleanup.
   ========================================================================== */

const FaceLiveness = (() => {
    let faceMesh = null;
    let camera = null;
    let videoElement = null;
    let onStateChangeCallback = null;

    let isRunning = false;
    let isProcessingFrame = false;
    let activeSessionId = 0;

    let eyeClosed = false;
    let blinkCount = 0;
    let lastBlinkTimestamp = 0;
    let openEarBaseline = null;

    const MIN_BLINK_INTERVAL_MS = 140;

    /**
     * Computes the average Eye Aspect Ratio (EAR) across both eyes using
     * six anatomical MediaPipe Face Mesh landmarks per eye.
     */
    function calcEAR(landmarks) {
        const leftEye = [362, 385, 387, 263, 373, 380];
        const rightEye = [33, 160, 158, 133, 153, 144];
        const calcDist = (p1, p2) => Math.hypot(p1.x - p2.x, p1.y - p2.y);

        const calcSingleEye = (eye) => {
            const verticalA = calcDist(landmarks[eye[1]], landmarks[eye[5]]);
            const verticalB = calcDist(landmarks[eye[2]], landmarks[eye[4]]);
            const horizontalC = Math.max(0.001, calcDist(landmarks[eye[0]], landmarks[eye[3]]));
            return (verticalA + verticalB) / (2.0 * horizontalC);
        };

        return (calcSingleEye(leftEye) + calcSingleEye(rightEye)) / 2.0;
    }

    /**
     * Estimates horizontal head rotation (Yaw) using the distance ratio from
     * the nose tip (1) to the left (234) and right (454) cheek landmarks.
     * On the un-mirrored camera feed: ~1.0 is frontal, >1.30 is left turn,
     * and <0.70 is right turn.
     */
    function calcYaw(landmarks) {
        const noseTip = landmarks[1];
        const leftCheek = landmarks[234];
        const rightCheek = landmarks[454];

        const leftDist = Math.max(0.001, noseTip.x - leftCheek.x);
        const rightDist = Math.max(0.001, rightCheek.x - noseTip.x);
        return leftDist / rightDist;
    }

    /**
     * Maintains an adaptive open-eye EAR baseline per user and returns dynamic
     * hysteresis thresholds suitable for varying eye shapes and eyeglasses.
     */
    function getAdaptiveEarThresholds(currentEar) {
        const clampedEar = Math.max(0.18, Math.min(0.42, currentEar));

        if (openEarBaseline === null) {
            openEarBaseline = clampedEar;
        } else if (!eyeClosed) {
            if (clampedEar > openEarBaseline) {
                openEarBaseline = openEarBaseline * 0.75 + clampedEar * 0.25;
            } else if (clampedEar >= openEarBaseline * 0.88) {
                openEarBaseline = openEarBaseline * 0.95 + clampedEar * 0.05;
            }
        }

        const closeThreshold = Math.max(0.14, Math.min(0.24, openEarBaseline * 0.78));
        const openThreshold = Math.max(closeThreshold + 0.025, Math.min(0.29, openEarBaseline * 0.89));
        return { closeThreshold, openThreshold };
    }

    /**
     * Processes each MediaPipe Face Mesh inference result and dispatches
     * tracking, missing-face, or multi-face states to the active listener.
     */
    function onResults(results) {
        if (!isRunning) return;

        const faces = results && results.multiFaceLandmarks ? results.multiFaceLandmarks : [];

        if (faces.length === 0) {
            eyeClosed = false;
            if (onStateChangeCallback) onStateChangeCallback("NO_FACE", null);
            return;
        }

        if (faces.length > 1) {
            eyeClosed = false;
            if (onStateChangeCallback) {
                onStateChangeCallback("MULTIPLE_FACES", { faceCount: faces.length });
            }
            return;
        }

        const landmarks = faces[0];
        const ear = calcEAR(landmarks);
        const yaw = calcYaw(landmarks);
        const { closeThreshold, openThreshold } = getAdaptiveEarThresholds(ear);

        // Adaptive hysteresis blink detector with debounce to prevent double-counting
        if (ear < closeThreshold) {
            eyeClosed = true;
        } else if (ear >= openThreshold && eyeClosed) {
            const now = performance.now();
            if (now - lastBlinkTimestamp >= MIN_BLINK_INTERVAL_MS) {
                blinkCount++;
                lastBlinkTimestamp = now;
            }
            eyeClosed = false;
        }

        const isEyeOpen = !eyeClosed && ear >= openThreshold;

        if (onStateChangeCallback) {
            onStateChangeCallback("TRACKING", {
                ear,
                yaw,
                blinkCount,
                isEyeOpen,
            });
        }
    }

    /**
     * Halts MediaPipe frame processing and releases all active webcam media tracks.
     */
    function stopCameraStream() {
        activeSessionId++;
        isRunning = false;
        isProcessingFrame = false;

        if (camera) {
            try {
                camera.stop();
            } catch (err) {
                console.warn("[FaceLiveness] Error stopping MediaPipe camera:", err);
            }
            camera = null;
        }

        if (videoElement && videoElement.srcObject) {
            const tracks = videoElement.srcObject.getTracks();
            tracks.forEach((track) => {
                // Detach unexpected-disconnect handler before stopping intentionally
                track.onended = null;
                track.stop();
            });
            videoElement.srcObject = null;
        }
    }

    return {
        /**
         * Initializes the local MediaPipe Face Mesh pipeline and binds it to
         * the specified <video> element ID.
         */
        init: async function (videoId, callback, onErrorCallback) {
            stopCameraStream();

            const sessionId = activeSessionId;
            videoElement = document.getElementById(videoId);
            onStateChangeCallback = callback;
            blinkCount = 0;
            eyeClosed = false;
            lastBlinkTimestamp = 0;
            openEarBaseline = null;

            if (!videoElement) {
                if (onErrorCallback) {
                    onErrorCallback("Camera preview element was not found on this page.");
                }
                return;
            }

            if (typeof FaceMesh === "undefined" || typeof Camera === "undefined") {
                if (onErrorCallback) {
                    onErrorCallback("Offline face tracking engine failed to load. Please refresh the page.");
                }
                return;
            }

            if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
                if (onErrorCallback) {
                    onErrorCallback("Webcam access is not supported in this browser context.");
                }
                return;
            }

            isRunning = true;

            try {
                if (!faceMesh) {
                    faceMesh = new FaceMesh({
                        locateFile: (file) => `/static/js/mediapipe/face_mesh/${file}`,
                    });
                    faceMesh.setOptions({
                        maxNumFaces: 2,
                        refineLandmarks: true,
                        minDetectionConfidence: 0.55,
                        minTrackingConfidence: 0.55,
                    });
                    faceMesh.onResults(onResults);
                }

                camera = new Camera(videoElement, {
                    onFrame: async () => {
                        if (
                            !isRunning ||
                            isProcessingFrame ||
                            sessionId !== activeSessionId ||
                            !videoElement ||
                            videoElement.readyState < 2
                        ) {
                            return;
                        }

                        isProcessingFrame = true;
                        try {
                            await faceMesh.send({ image: videoElement });
                        } catch (frameErr) {
                            if (isRunning) {
                                console.warn("[FaceLiveness] Frame inference skipped:", frameErr);
                            }
                        } finally {
                            isProcessingFrame = false;
                        }
                    },
                    width: 640,
                    height: 480,
                });

                await camera.start();

                // Release hardware immediately if the modal was closed while awaiting camera start
                if (!isRunning || sessionId !== activeSessionId) {
                    stopCameraStream();
                    return;
                }

                if (videoElement.srcObject) {
                    const videoTrack = videoElement.srcObject.getVideoTracks()[0];
                    if (videoTrack) {
                        videoTrack.onended = () => {
                            if (!isRunning || sessionId !== activeSessionId) return;
                            stopCameraStream();
                            if (onErrorCallback) {
                                onErrorCallback("Camera disconnected unexpectedly. Please reconnect and try again.");
                            }
                        };
                    }
                }
            } catch (err) {
                stopCameraStream();
                console.error("[FaceLiveness] Camera initialization failed:", err);
                if (onErrorCallback) {
                    onErrorCallback(
                        "Unable to access webcam. Please grant camera permissions and ensure no other app is using it."
                    );
                }
            }
        },

        /**
         * Resets blink count and eye state between challenge steps while preserving
         * the calibrated open-eye EAR baseline.
         */
        resetBlinks: () => {
            blinkCount = 0;
            eyeClosed = false;
        },

        /**
         * Stops liveness tracking and turns off the active camera hardware stream.
         */
        stop: () => {
            stopCameraStream();
        },
    };
})();