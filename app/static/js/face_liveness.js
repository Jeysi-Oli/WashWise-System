/* ==========================================================================
   WASHWISE - FACE LIVENESS ENGINE (MediaPipe Face Mesh Wrapper)
   Computes Eye Aspect Ratio (EAR) for blink detection and horizontal Nose-to-Cheek
   ratios for Head Yaw estimation. Includes safe hardware stream cleanup.
   ========================================================================== */

const FaceLiveness = (() => {
    let faceMesh = null;
    let camera = null;
    let videoElement = null;
    let onStateChangeCallback = null;
    let eyeClosed = false;
    let blinkCount = 0;
    let isRunning = false;

    /**
     * Computes the average Eye Aspect Ratio (EAR) across both eyes.
     * EAR drops toward 0 when eyes close and returns above ~0.30 when open.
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
     * Estimates horizontal head rotation (Yaw) using the ratio of distances
     * from the nose tip (landmark 1) to the left (234) and right (454) cheeks.
     * Note: Because MediaPipe processes the un-mirrored camera feed:
     *   - Looking straight yields ~1.0 (0.75 to 1.25)
     *   - Physically turning head LEFT yields > 1.30
     *   - Physically turning head RIGHT yields < 0.70
     */
    function calcYaw(landmarks) {
        const noseTip = landmarks[1];
        const leftCheek = landmarks[234];
        const rightCheek = landmarks[454];

        // Guard against division by zero or negative sign flips on extreme head turns
        const leftDist = Math.max(0.001, noseTip.x - leftCheek.x);
        const rightDist = Math.max(0.001, rightCheek.x - noseTip.x);
        return leftDist / rightDist;
    }

    /**
     * Callback invoked by MediaPipe on every processed video frame.
     */
    function onResults(results) {
        if (!isRunning) return;

        if (!results.multiFaceLandmarks || results.multiFaceLandmarks.length === 0) {
            if (onStateChangeCallback) onStateChangeCallback('NO_FACE', null);
            return;
        }

        const landmarks = results.multiFaceLandmarks[0];
        const ear = calcEAR(landmarks);
        const yaw = calcYaw(landmarks);

        // Hysteresis blink detector: eye must close (< 0.24) then reopen (> 0.29)
        if (ear < 0.24) {
            eyeClosed = true;
        } else if (ear > 0.29 && eyeClosed) {
            blinkCount++;
            eyeClosed = false;
        }

        if (onStateChangeCallback) {
            onStateChangeCallback('TRACKING', { ear, yaw, blinkCount });
        }
    }

    /**
     * Stops the MediaPipe camera loop and releases all hardware webcam tracks.
     */
    function stopCameraStream() {
        isRunning = false;
        if (camera) {
            try {
                camera.stop();
            } catch (e) {
                console.warn("[FaceLiveness] Error stopping MediaPipe camera:", e);
            }
            camera = null;
        }
        if (videoElement && videoElement.srcObject) {
            const tracks = videoElement.srcObject.getTracks();
            tracks.forEach(track => track.stop());
            videoElement.srcObject = null;
        }
    }

    return {
        init: async function(videoId, callback, onErrorCallback) {
            stopCameraStream();

            videoElement = document.getElementById(videoId);
            onStateChangeCallback = callback;
            blinkCount = 0;
            eyeClosed = false;
            isRunning = true;

            try {
                if (!faceMesh) {
                    faceMesh = new FaceMesh({
                        locateFile: (file) => `/static/js/mediapipe/face_mesh/${file}`
                    });
                    faceMesh.setOptions({
                        maxNumFaces: 1,
                        refineLandmarks: true,
                        minDetectionConfidence: 0.5,
                        minTrackingConfidence: 0.5
                    });
                    faceMesh.onResults(onResults);
                }

                camera = new Camera(videoElement, {
                    onFrame: async () => {
                        if (isRunning && videoElement && videoElement.readyState >= 2) {
                            await faceMesh.send({ image: videoElement });
                        }
                    },
                    width: 640,
                    height: 480
                });

                await camera.start();

                // Listen for unexpected hardware camera disconnects mid-scan
                if (videoElement.srcObject) {
                    const videoTrack = videoElement.srcObject.getVideoTracks()[0];
                    if (videoTrack) {
                        videoTrack.onended = () => {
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
                    onErrorCallback("Unable to access webcam. Please grant camera permissions and ensure no other app is using it.");
                }
            }
        },

        /**
         * Resets the blink counter between challenge steps so pre-step blinks do not bleed over.
         */
        resetBlinks: () => {
            blinkCount = 0;
            eyeClosed = false;
        },

        stop: () => {
            stopCameraStream();
        }
    };
})();