"""
==============================================================================
MODULE: app/biometric_utils.py
DESCRIPTION: Unified OpenCV 128-D Biometric Engine with CLAHE illumination
             normalization, mirror-symmetric head-turn stability, Fernet
             AES-128 encryption, and legacy encoding detection.
==============================================================================
"""

import os
import json
import base64
import pickle
import cv2
import numpy as np
from cryptography.fernet import Fernet

# Signature value stored at index 127 to distinguish calibrated OpenCV 128-D
# encodings from legacy dlib encodings stored in the database.
OPENCV_SIGNATURE_VAL = 0.7777777
OPENCV_VEC_SCALE = 0.48


def _get_fernet():
    """Initializes the Fernet cipher using FERNET_KEY from environment variables."""
    key = os.getenv('FERNET_KEY')
    if not key:
        raise ValueError("FERNET_KEY is missing from the .env file.")
    return Fernet(key.encode() if isinstance(key, str) else key)


def base64_to_image(base64_string):
    """Decodes a Base64 data URL from the webcam canvas into an OpenCV BGR image."""
    if not base64_string:
        return None
    try:
        if ',' in base64_string:
            base64_string = base64_string.split(',', 1)[1]
        img_bytes = base64.b64decode(base64_string)
        np_arr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        return img
    except Exception as e:
        print(f"[BASE64 DECODE ERROR] {e}")
        return None


def _locate_face_roi(bgr_image):
    """
    Extracts the primary face region using YCrCb skin-tone segmentation
    within the central frame, with a safe fallback to the oval guide region.
    Works 100% offline in OpenCV 5.0.0 without external XML dependencies.
    """
    h, w = bgr_image.shape[:2]
    gray = cv2.cvtColor(bgr_image, cv2.COLOR_BGR2GRAY)

    y_pad, x_pad = int(h * 0.12), int(w * 0.15)
    sub_bgr = bgr_image[y_pad:h - y_pad, x_pad:w - x_pad]

    try:
        ycrcb = cv2.cvtColor(sub_bgr, cv2.COLOR_BGR2YCrCb)
        lower_skin = np.array([0, 130, 75], dtype=np.uint8)
        upper_skin = np.array([255, 178, 130], dtype=np.uint8)
        mask = cv2.inRange(ycrcb, lower_skin, upper_skin)

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        coords = cv2.findNonZero(mask)
        if coords is not None and len(coords) > (sub_bgr.shape[0] * sub_bgr.shape[1] * 0.05):
            x, y, fw, fh = cv2.boundingRect(coords)
            if fw >= 32 and fh >= 32:
                return gray[y_pad + y:y_pad + y + fh, x_pad + x:x_pad + x + fw]
    except Exception:
        pass

    # Fallback: central oval region guided by the UI overlay
    cy1, cy2 = int(h * 0.18), int(h * 0.82)
    cx1, cx2 = int(w * 0.22), int(w * 0.78)
    return gray[cy1:cy2, cx1:cx2]


def get_face_encoding(image):
    """
    Extracts a stable, illumination-normalized 128-D facial feature vector.
    Uses mirror-symmetric averaging so Left/Right head turns match frontal
    scans reliably while remaining discriminative across different users.
    """
    if image is None or image.size == 0:
        return None

    h, w = image.shape[:2]
    if h < 40 or w < 40:
        return None

    face_roi = _locate_face_roi(image)
    if face_roi is None or face_roi.size == 0:
        return None

    # 1. Normalize lighting using CLAHE and resize to 64x64
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    norm_face = clahe.apply(cv2.resize(face_roi, (64, 64))).astype(np.float64) / 255.0

    # 2. Apply a soft center-focus mask to ignore background corners behind the head
    yy, xx = np.ogrid[-1:1:64j, -1:1:64j]
    ellipse_mask = np.clip(1.0 - 0.45 * (xx ** 2 + yy ** 2), 0.2, 1.0)
    weighted_face = norm_face * ellipse_mask

    # 3. Blend with horizontal mirror so Left/Right head turns stay consistent with Frontal
    sym_face = 0.5 * (weighted_face + cv2.flip(weighted_face, 1))

    # 4. Extract 127 structural, projection, and tone features
    spatial_64 = cv2.resize(sym_face, (8, 8), interpolation=cv2.INTER_AREA).flatten()
    proj_16x16 = cv2.resize(sym_face, (16, 16), interpolation=cv2.INTER_AREA)
    row_means_16 = np.mean(proj_16x16, axis=1)
    col_means_16 = np.mean(proj_16x16, axis=0)
    hist_31, _ = np.histogram(sym_face, bins=31, range=(0.0, 1.0))
    hist_31 = hist_31.astype(np.float64) / (sym_face.size + 1e-8)

    features_127 = np.concatenate([spatial_64, row_means_16, col_means_16, hist_31])
    features_127 = features_127 - np.mean(features_127)
    norm = np.linalg.norm(features_127)
    if norm < 1e-8:
        return None

    scaled_127 = (features_127 / norm) * OPENCV_VEC_SCALE

    # 5. Append exact OpenCV engine signature at index 127 (total = 128 dimensions)
    vec_128 = np.zeros(128, dtype=np.float64)
    vec_128[:127] = scaled_127
    vec_128[127] = OPENCV_SIGNATURE_VAL
    return vec_128


def is_opencv_encoding(encoding_array):
    """Returns True if the 128-D vector carries the calibrated OpenCV engine signature."""
    if encoding_array is None or len(encoding_array) != 128:
        return False
    return abs(float(encoding_array[127]) - OPENCV_SIGNATURE_VAL) < 1e-5


def face_distance(face_encodings, face_to_compare):
    """
    Computes the Euclidean distance between a list of 128-D face encodings
    and a target 128-D face encoding across the 127 facial feature dimensions.
    """
    if len(face_encodings) == 0:
        return np.empty((0))
    encodings_arr = np.asarray(face_encodings, dtype=np.float64)[:, :127]
    target_arr = np.asarray(face_to_compare, dtype=np.float64)[:127]
    return np.linalg.norm(encodings_arr - target_arr, axis=1)


def compare_faces(known_face_encodings, face_encoding_to_check, tolerance=0.6):
    """Compares known face encodings against a candidate encoding under the specified tolerance."""
    distances = face_distance(known_face_encodings, face_encoding_to_check)
    return list(distances <= tolerance)


def check_liveness(img1, img2, threshold=500):
    """
    Verifies physical movement between two sequential video frames using
    pixel-level absolute difference to prevent static photo spoofing.
    """
    if img1 is None or img2 is None:
        return False
    try:
        g1 = cv2.cvtColor(cv2.resize(img1, (320, 240)), cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(cv2.resize(img2, (320, 240)), cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(g1, g2)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        non_zero = cv2.countNonZero(thresh)
        return non_zero >= threshold
    except Exception as e:
        print(f"[LIVENESS CHECK ERROR] {e}")
        return False


def encrypt_encoding(encoding_array):
    """Serializes and encrypts a 128-D numpy face encoding using Fernet AES-128."""
    cipher = _get_fernet()
    raw_bytes = pickle.dumps(np.asarray(encoding_array, dtype=np.float64))
    return cipher.encrypt(raw_bytes)


def decrypt_encoding(encrypted_data):
    """
    Decrypts a stored Fernet token back into a 128-D numpy array.
    Supports pickle, JSON list, and raw float64 byte buffers.
    """
    cipher = _get_fernet()
    token = encrypted_data.encode() if isinstance(encrypted_data, str) else bytes(encrypted_data)
    raw_bytes = cipher.decrypt(token)

    try:
        arr = pickle.loads(raw_bytes)
        return np.asarray(arr, dtype=np.float64).flatten()
    except Exception:
        pass

    try:
        arr = json.loads(raw_bytes.decode('utf-8'))
        return np.asarray(arr, dtype=np.float64).flatten()
    except Exception:
        pass

    return np.frombuffer(raw_bytes, dtype=np.float64).copy()