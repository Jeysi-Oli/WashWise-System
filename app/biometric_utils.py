"""
==============================================================================
MODULE: app/biometric_utils.py
DESCRIPTION: Cryptographic helpers (Fernet AES-128), OpenCV image decoding,
             128-D dlib facial feature extraction, and ROI liveness detection.
==============================================================================
"""

import os
import base64
import json
import numpy as np
import cv2
import face_recognition
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app


# ==============================================================================
# 1. ENCRYPTION SETUP (THE VAULT KEY - DATA PRIVACY ACT COMPLIANCE)
# ==============================================================================
def get_fernet():
    """
    Loads and sanitizes the symmetric Fernet key (AES-128-CBC + HMAC-SHA256)
    from the Flask configuration / .env file.
    """
    key = current_app.config.get('FERNET_KEY') or os.getenv('FERNET_KEY')
    if not key:
        raise ValueError("CRITICAL: FERNET_KEY is missing from .env or config.py")

    # Sanitize accidental whitespace or surrounding quotes from .env files
    if isinstance(key, str):
        key = key.strip().strip('"').strip("'").encode('utf-8')

    return Fernet(key)


def encrypt_encoding(face_encoding_array):
    """
    Serializes a 128-D NumPy face encoding array into JSON and encrypts it
    into a URL-safe base64 ciphertext string for storage in MySQL LONGTEXT.
    """
    if face_encoding_array is None:
        raise ValueError("Cannot encrypt an empty face encoding.")

    fernet = get_fernet()
    encoding_list = face_encoding_array.tolist()
    encoding_json = json.dumps(encoding_list)
    encrypted_bytes = fernet.encrypt(encoding_json.encode('utf-8'))
    return encrypted_bytes.decode('utf-8')


def decrypt_encoding(encrypted_string):
    """
    Decrypts the ciphertext string from MySQL back into a 128-D float64 NumPy array.
    Raises a ValueError if the ciphertext was tampered with or the key is invalid.
    """
    if not encrypted_string:
        raise ValueError("Empty encrypted encoding string.")

    try:
        fernet = get_fernet()
        decrypted_bytes = fernet.decrypt(encrypted_string.encode('utf-8'))
        encoding_json = decrypted_bytes.decode('utf-8')
        encoding_list = json.loads(encoding_json)
        # Enforce float64 dtype required by dlib / face_recognition distance math
        return np.array(encoding_list, dtype=np.float64)
    except (InvalidToken, ValueError, json.JSONDecodeError) as err:
        raise ValueError(f"Biometric decryption failed or tampered record: {err}")


# ==============================================================================
# 2. IMAGE CONVERSION & 128-D FEATURE EXTRACTION
# ==============================================================================
def base64_to_image(base64_string, max_length=2_000_000):
    """
    Safely converts a Base64 Data URL string from HTML5 Canvas into an OpenCV
    BGR image matrix. Includes a 2MB character limit to prevent RAM DoS attacks.
    """
    if not base64_string or not isinstance(base64_string, str):
        return None

    # Application-layer Denial-of-Service (DoS) protection against oversized payloads
    if len(base64_string) > max_length:
        return None

    if "," in base64_string:
        base64_string = base64_string.split(",", 1)[1]

    try:
        image_bytes = base64.b64decode(base64_string)
        np_array = np.frombuffer(image_bytes, np.uint8)
        image = cv2.imdecode(np_array, cv2.IMREAD_COLOR)
        # Immediately release intermediate byte buffers from memory
        del np_array, image_bytes
        return image
    except Exception:
        return None


def get_face_encoding(image):
    """
    Extracts the 128-D facial encoding of the primary foreground user.
    - Downscales high-resolution images (> 1200px) to prevent CPU/RAM spikes.
    - Filters out small background faces (e.g., panelists or bystanders during a live demo)
      while rejecting the frame if two prominent foreground faces are present.
    """
    if image is None:
        return None

    try:
        # Downscale oversized images (e.g., 12MP ID uploads) so dlib HOG does not freeze
        max_dim = 1200
        h, w = image.shape[:2]
        if max(h, w) > max_dim:
            scale = max_dim / float(max(h, w))
            work_img = cv2.resize(
                image,
                (int(w * scale), int(h * scale)),
                interpolation=cv2.INTER_AREA
            )
        else:
            work_img = image

        rgb_image = cv2.cvtColor(work_img, cv2.COLOR_BGR2RGB)
        face_locations = face_recognition.face_locations(rgb_image, model="hog")

        if not face_locations:
            del rgb_image
            return None

        # Helper to compute bounding-box area: (bottom - top) * (right - left)
        def _box_area(box):
            top, right, bottom, left = box
            return max(0, bottom - top) * max(0, right - left)

        # Sort detected faces from largest (closest to camera) to smallest
        sorted_faces = sorted(face_locations, key=_box_area, reverse=True)
        primary_face = sorted_faces[0]

        # Security check: If a second face is > 50% the size of the primary face,
        # reject the scan to prevent side-by-side spoofing. Small background faces are ignored.
        if len(sorted_faces) > 1:
            if _box_area(sorted_faces[1]) > (_box_area(primary_face) * 0.50):
                del rgb_image
                return None

        encodings = face_recognition.face_encodings(rgb_image, [primary_face])
        del rgb_image  # Explicitly free RGB matrix from memory

        return encodings[0] if encodings else None
    except Exception as err:
        print(f"[FACE ENCODING ERROR] {err}")
        return None


# ==============================================================================
# 3. ANTI-SPOOFING (REGION-OF-INTEREST LIVENESS CHECK)
# ==============================================================================
def check_liveness(image1, image2, threshold=500):
    """
    Verifies physical motion between two consecutive frames within the central
    face Region of Interest (ROI).
    - Prevents OpenCV crashes on mismatched dimensions.
    - Applies Gaussian smoothing to ignore webcam ISO noise.
    - Enforces both a minimum motion threshold (blocks static photos) and a
      maximum threshold (blocks complete frame-swap / scene-cut spoofing).
    """
    if image1 is None or image2 is None:
        return False

    # Prevent OpenCV absdiff crash if frame resolutions do not match
    if image1.shape != image2.shape:
        return False

    h, w = image1.shape[:2]
    if h < 100 or w < 100:
        return False

    # Crop to the central Region of Interest (middle 60% width, 70% height)
    # matching the SVG oval guide on the frontend so background movement is ignored
    y1, y2 = int(h * 0.15), int(h * 0.85)
    x1, x2 = int(w * 0.20), int(w * 0.80)
    roi1 = image1[y1:y2, x1:x2]
    roi2 = image2[y1:y2, x1:x2]

    # Convert to grayscale and blur to remove camera sensor grain/flicker
    gray1 = cv2.cvtColor(roi1, cv2.COLOR_BGR2GRAY)
    gray2 = cv2.cvtColor(roi2, cv2.COLOR_BGR2GRAY)
    gray1 = cv2.GaussianBlur(gray1, (5, 5), 0)
    gray2 = cv2.GaussianBlur(gray2, (5, 5), 0)

    # Calculate pixel-wise absolute difference inside the face ROI
    diff = cv2.absdiff(gray1, gray2)
    _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
    non_zero_count = cv2.countNonZero(thresh)

    # Upper-bound guard: if > 75% of the entire ROI changed at once, reject as a scene cut
    roi_area = (y2 - y1) * (x2 - x1)
    max_allowed_diff = int(roi_area * 0.75)

    del gray1, gray2, diff, thresh
    return threshold < non_zero_count < max_allowed_diff