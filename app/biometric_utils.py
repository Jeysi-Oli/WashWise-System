"""
==============================================================================
MODULE: app/biometric_utils.py
DESCRIPTION: Offline OpenCV YuNet + SFace 128-D Biometric Engine.
             Uses fixed-size letterboxed YuNet inference for OpenCV 5.x
             stability, 5-point landmark alignment, automatic ID orientation
             recovery, Laplacian blur and lighting checks, bounded head-pose
             liveness verification, EXIF-free image sanitization, and
             JSON-serialized Fernet AES-128 template encryption.
==============================================================================
"""

import base64
import json
import logging
import os
import threading
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app

from config import Config

logger = logging.getLogger(__name__)

# Suppress benign OpenCV 5.x DNN backend info/warning notices while preserving errors
try:
    if hasattr(cv2, "setLogLevel"):
        cv2.setLogLevel(2)
    elif hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
except Exception:
    pass

# Offline ONNX model file paths bundled under app/models/
_MODELS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
_YUNET_MODEL_PATH = os.path.join(_MODELS_DIR, "face_detection_yunet_2023mar.onnx")
_SFACE_MODEL_PATH = os.path.join(_MODELS_DIR, "face_recognition_sface_2021dec.onnx")

# Engine version identifier stored inside encrypted biometric JSON payloads
BIOMETRIC_ENGINE_VERSION = "sface_v1"

# Fixed YuNet inference resolution to avoid dynamic graph resizing across mixed image sizes
_YUNET_INPUT_SIZE = 640

# Image safety and preprocessing bounds
_MAX_BASE64_BYTES = 6 * 1024 * 1024       # 6 MB cap per single webcam frame
_MAX_IMAGE_PIXELS = 40_000_000            # 40 MP decompression-bomb ceiling
_MAX_WORKING_DIMENSION = 1600             # Maximum side length for inference/storage
_MIN_IMAGE_DIMENSION = 60                 # Minimum valid frame width/height

# Face quality gates evaluated on the aligned 112x112 grayscale face crop
WEBCAM_MIN_SHARPNESS = 35.0
ID_MIN_SHARPNESS = 22.0
MIN_FACE_BRIGHTNESS = 28.0
MAX_FACE_BRIGHTNESS = 235.0
MIN_WEBCAM_FACE_PIXELS = 56
MIN_ID_FACE_PIXELS = 32

# Thread-safe lazy singletons for YuNet and SFace inference
_MODEL_LOCK = threading.Lock()
_YUNET_DETECTOR = None
_SFACE_RECOGNIZER = None


@dataclass
class FaceAnalysisResult:
    """Structured output returned by analyze_face() for biometric validation."""

    ok: bool
    encoding: Optional[np.ndarray] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    sharpness: float = 0.0
    brightness: float = 0.0
    confidence: float = 0.0
    yaw_ratio: float = 0.5
    face_count: int = 0
    bbox: Optional[tuple[int, int, int, int]] = None


def _get_fernet() -> Fernet:
    """Initializes the Fernet cipher from Flask app config or Config.FERNET_KEY."""
    try:
        key = current_app.config.get("FERNET_KEY", Config.FERNET_KEY)
    except RuntimeError:
        key = Config.FERNET_KEY

    if not key:
        raise ValueError("FERNET_KEY is missing from application configuration.")
    return Fernet(key.encode("utf-8") if isinstance(key, str) else key)


def _get_models():
    """Lazily loads offline YuNet and SFace ONNX models at fixed input dimensions."""
    global _YUNET_DETECTOR, _SFACE_RECOGNIZER

    if _YUNET_DETECTOR is not None and _SFACE_RECOGNIZER is not None:
        return _YUNET_DETECTOR, _SFACE_RECOGNIZER

    if not os.path.isfile(_YUNET_MODEL_PATH):
        raise FileNotFoundError(f"YuNet model file not found: {_YUNET_MODEL_PATH}")
    if not os.path.isfile(_SFACE_MODEL_PATH):
        raise FileNotFoundError(f"SFace model file not found: {_SFACE_MODEL_PATH}")

    _YUNET_DETECTOR = cv2.FaceDetectorYN.create(
        model=_YUNET_MODEL_PATH,
        config="",
        input_size=(_YUNET_INPUT_SIZE, _YUNET_INPUT_SIZE),
        score_threshold=0.72,
        nms_threshold=0.30,
        top_k=10,
    )
    _SFACE_RECOGNIZER = cv2.FaceRecognizerSF.create(
        model=_SFACE_MODEL_PATH,
        config="",
    )
    logger.info("[BIOMETRICS] Offline YuNet + SFace models initialized.")
    return _YUNET_DETECTOR, _SFACE_RECOGNIZER


def _downscale_if_needed(bgr_image: np.ndarray, max_dim: int = _MAX_WORKING_DIMENSION) -> np.ndarray:
    """Resizes oversized images while preserving aspect ratio to bound memory usage."""
    h, w = bgr_image.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return bgr_image

    scale = max_dim / float(longest)
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(bgr_image, (new_w, new_h), interpolation=cv2.INTER_AREA)


def _detect_faces_letterboxed(detector, bgr_image: np.ndarray) -> Optional[np.ndarray]:
    """
    Runs YuNet detection on a fixed 640x640 aspect-preserving letterbox canvas
    and rescales detected bounding boxes and 5-point landmarks back to original
    image coordinates.
    """
    h, w = bgr_image.shape[:2]
    scale = _YUNET_INPUT_SIZE / float(max(h, w))
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))

    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(bgr_image, (new_w, new_h), interpolation=interp)

    canvas = np.zeros((_YUNET_INPUT_SIZE, _YUNET_INPUT_SIZE, 3), dtype=np.uint8)
    canvas[:new_h, :new_w] = resized

    _, raw_faces = detector.detect(canvas)
    if raw_faces is None or len(raw_faces) == 0:
        return None

    mapped_faces = np.asarray(raw_faces, dtype=np.float32).copy()
    mapped_faces[:, :14] /= float(scale)
    return mapped_faces


def decode_image_bytes(raw_bytes: bytes, max_dim: int = _MAX_WORKING_DIMENSION) -> Optional[np.ndarray]:
    """Decodes raw image bytes into a validated, memory-bounded OpenCV BGR array."""
    if not raw_bytes or len(raw_bytes) > Config.MAX_CONTENT_LENGTH:
        return None

    np_arr = None
    try:
        np_arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return None

        h, w = img.shape[:2]
        if h < _MIN_IMAGE_DIMENSION or w < _MIN_IMAGE_DIMENSION:
            return None
        if (h * w) > _MAX_IMAGE_PIXELS:
            logger.warning("[BIOMETRICS] Rejected oversized image (%dx%d).", w, h)
            return None

        return _downscale_if_needed(img, max_dim=max_dim)
    except Exception as exc:
        logger.warning("[BIOMETRICS] Failed to decode image bytes: %s", exc)
        return None
    finally:
        del np_arr


def base64_to_image(base64_string: str) -> Optional[np.ndarray]:
    """Decodes a Base64 webcam data URL into a validated OpenCV BGR image."""
    if not base64_string or not isinstance(base64_string, str):
        return None

    try:
        payload = base64_string.split(",", 1)[1] if "," in base64_string else base64_string
        if len(payload) > int(_MAX_BASE64_BYTES * 1.4):
            logger.warning("[BIOMETRICS] Rejected oversized Base64 frame payload.")
            return None

        img_bytes = base64.b64decode(payload, validate=True)
        if len(img_bytes) > _MAX_BASE64_BYTES:
            return None
        return decode_image_bytes(img_bytes)
    except Exception as exc:
        logger.warning("[BIOMETRICS] Base64 decode failed: %s", exc)
        return None


def sanitize_and_save_image(bgr_image: np.ndarray, dest_path: str, ext: str = ".jpg") -> bool:
    """
    Re-encodes a decoded OpenCV BGR image to disk to strip EXIF/GPS metadata
    and eliminate embedded polyglot file payloads.
    """
    if bgr_image is None or bgr_image.size == 0:
        return False

    safe_img = _downscale_if_needed(bgr_image, max_dim=_MAX_WORKING_DIMENSION)
    ext_lower = ext.lower()
    try:
        if ext_lower == ".png":
            return bool(cv2.imwrite(dest_path, safe_img, [cv2.IMWRITE_PNG_COMPRESSION, 6]))
        return bool(cv2.imwrite(dest_path, safe_img, [cv2.IMWRITE_JPEG_QUALITY, 90]))
    except Exception as exc:
        logger.error("[BIOMETRICS] Failed to save sanitized image to disk: %s", exc)
        return False


def _compute_yaw_ratio(face_row: np.ndarray) -> float:
    """
    Computes the normalized horizontal nose position within the detected face
    bounding box (bounded within [0.0, 1.0]). Frontal poses center near 0.50;
    left and right head turns shift cleanly in opposing directions.
    """
    box_x = float(face_row[0])
    box_w = max(1.0, float(face_row[2]))
    nose_x = float(face_row[8])
    return float(np.clip((nose_x - box_x) / box_w, 0.0, 1.0))


def _evaluate_aligned_quality(aligned_bgr: np.ndarray) -> tuple[float, float]:
    """Calculates Laplacian sharpness variance and mean brightness on the aligned 112x112 face crop."""
    gray = cv2.cvtColor(aligned_bgr, cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    brightness = float(np.mean(gray))
    return sharpness, brightness


def analyze_face(image: np.ndarray, is_id_card: bool = False) -> FaceAnalysisResult:
    """
    Runs the full YuNet detection, quality gating, 5-point alignment, and SFace
    128-D embedding extraction pipeline on a BGR image.

    Args:
        image: OpenCV BGR image array.
        is_id_card: If True, retries rotated orientations for sideways ID uploads,
                    relaxes blur/size bounds for printed IDs, and selects the
                    largest primary portrait when small hologram ghost faces exist.

    Returns:
        FaceAnalysisResult containing the L2-normalized 128-D vector or a descriptive error.
    """
    if image is None or image.size == 0:
        return FaceAnalysisResult(
            ok=False,
            error_code="invalid_image",
            error_message="Unable to read the image. Please try again.",
        )

    work_img = _downscale_if_needed(image, max_dim=_MAX_WORKING_DIMENSION)

    with _MODEL_LOCK:
        detector, recognizer = _get_models()
        raw_faces = _detect_faces_letterboxed(detector, work_img)

        # Retry rotated orientations automatically for sideways phone photos of Valid IDs
        if (raw_faces is None or len(raw_faces) == 0) and is_id_card:
            for rot_code in (
                cv2.ROTATE_90_CLOCKWISE,
                cv2.ROTATE_90_COUNTERCLOCKWISE,
                cv2.ROTATE_180,
            ):
                rotated_img = cv2.rotate(work_img, rot_code)
                candidate_faces = _detect_faces_letterboxed(detector, rotated_img)
                if candidate_faces is not None and len(candidate_faces) > 0:
                    work_img = rotated_img
                    raw_faces = candidate_faces
                    break

        if raw_faces is None or len(raw_faces) == 0:
            return FaceAnalysisResult(
                ok=False,
                error_code="no_face",
                error_message=(
                    "No clear face was detected on your ID photo. Please upload a clearer photo."
                    if is_id_card
                    else "No face detected in frame. Keep your face centered inside the oval."
                ),
            )

        # Sort detected faces by bounding-box area (largest primary face first)
        faces_sorted = sorted(
            raw_faces,
            key=lambda row: float(row[2]) * float(row[3]),
            reverse=True,
        )
        primary = faces_sorted[0]
        primary_w, primary_h = float(primary[2]), float(primary[3])
        primary_area = max(1.0, primary_w * primary_h)
        primary_conf = float(primary[14])

        # Enforce single-face rule on live webcam captures (ignore tiny background false positives)
        if not is_id_card and len(faces_sorted) > 1:
            prominent_faces = [
                f for f in faces_sorted
                if (float(f[2]) * float(f[3])) >= (primary_area * 0.22) and float(f[14]) >= 0.78
            ]
            if len(prominent_faces) > 1:
                return FaceAnalysisResult(
                    ok=False,
                    error_code="multiple_faces",
                    error_message="Multiple faces detected. Ensure only your face is in front of the camera.",
                    face_count=len(prominent_faces),
                )

        min_face_px = MIN_ID_FACE_PIXELS if is_id_card else MIN_WEBCAM_FACE_PIXELS
        if primary_w < min_face_px or primary_h < min_face_px:
            return FaceAnalysisResult(
                ok=False,
                error_code="face_too_small",
                error_message=(
                    "The portrait on your ID photo is too small. Please crop closer or take a clearer photo."
                    if is_id_card
                    else "Your face is too far from the camera. Move closer inside the oval."
                ),
                confidence=primary_conf,
                face_count=len(faces_sorted),
            )

        # Align face on the full-resolution image using YuNet's 5 landmarks -> 112x112 BGR crop
        aligned_face = recognizer.alignCrop(work_img, primary)
        sharpness, brightness = _evaluate_aligned_quality(aligned_face)

        min_sharpness = ID_MIN_SHARPNESS if is_id_card else WEBCAM_MIN_SHARPNESS
        if sharpness < min_sharpness:
            return FaceAnalysisResult(
                ok=False,
                error_code="blurry",
                error_message=(
                    "Your ID photo is too blurry. Please upload a sharp, in-focus photo."
                    if is_id_card
                    else "Camera scan is too blurry. Clean your lens, hold still, and try again."
                ),
                sharpness=sharpness,
                brightness=brightness,
                confidence=primary_conf,
                face_count=len(faces_sorted),
            )

        if brightness < MIN_FACE_BRIGHTNESS:
            return FaceAnalysisResult(
                ok=False,
                error_code="too_dark",
                error_message="Lighting is too dark. Please move to a brighter area and try again.",
                sharpness=sharpness,
                brightness=brightness,
                confidence=primary_conf,
                face_count=len(faces_sorted),
            )

        if brightness > MAX_FACE_BRIGHTNESS:
            return FaceAnalysisResult(
                ok=False,
                error_code="overexposed",
                error_message="Image is overexposed due to glare. Reduce harsh direct light and try again.",
                sharpness=sharpness,
                brightness=brightness,
                confidence=primary_conf,
                face_count=len(faces_sorted),
            )

        # Extract 128-D SFace deep-learning embedding and L2-normalize to unit length
        raw_feature = recognizer.feature(aligned_face)

    vec = np.asarray(raw_feature, dtype=np.float64).flatten()
    norm = float(np.linalg.norm(vec))
    if vec.shape[0] != 128 or norm < 1e-8:
        return FaceAnalysisResult(
            ok=False,
            error_code="feature_failed",
            error_message="Failed to extract facial features. Please try scanning again.",
        )

    unit_vec = vec / norm
    yaw_ratio = _compute_yaw_ratio(primary)
    bbox = (int(primary[0]), int(primary[1]), int(primary[2]), int(primary[3]))

    return FaceAnalysisResult(
        ok=True,
        encoding=unit_vec,
        sharpness=sharpness,
        brightness=brightness,
        confidence=primary_conf,
        yaw_ratio=yaw_ratio,
        face_count=len(faces_sorted),
        bbox=bbox,
    )


def get_face_encoding(image: np.ndarray, is_id_card: bool = False) -> Optional[np.ndarray]:
    """Convenience wrapper returning only the L2-normalized 128-D SFace vector or None."""
    result = analyze_face(image, is_id_card=is_id_card)
    return result.encoding if result.ok else None


def cosine_similarity(encoding_a: np.ndarray, encoding_b: np.ndarray) -> float:
    """
    Computes the SFace cosine similarity between two 128-D facial embeddings.
    Higher values indicate stronger facial similarity (range: -1.0 to 1.0).
    """
    a = np.asarray(encoding_a, dtype=np.float64).flatten()
    b = np.asarray(encoding_b, dtype=np.float64).flatten()
    if a.shape != (128,) or b.shape != (128,):
        return -1.0

    norm_a = float(np.linalg.norm(a))
    norm_b = float(np.linalg.norm(b))
    if norm_a < 1e-8 or norm_b < 1e-8:
        return -1.0

    return float(np.dot(a / norm_a, b / norm_b))


def face_distance(face_encodings, face_to_compare) -> np.ndarray:
    """
    Computes the Euclidean L2 distance between known 128-D SFace encodings
    and a candidate encoding (lower values indicate closer similarity).
    """
    if len(face_encodings) == 0:
        return np.empty((0,), dtype=np.float64)

    encodings_arr = np.asarray(face_encodings, dtype=np.float64)
    target_arr = np.asarray(face_to_compare, dtype=np.float64).flatten()
    return np.linalg.norm(encodings_arr - target_arr, axis=1)


def compare_faces(known_face_encodings, face_encoding_to_check, tolerance: float = 1.08) -> list[bool]:
    """Compares known L2-normalized SFace encodings under an L2 distance tolerance."""
    distances = face_distance(known_face_encodings, face_encoding_to_check)
    return [bool(d <= tolerance) for d in distances]


def check_liveness(img1: np.ndarray, img2: np.ndarray, threshold: int = 1200) -> bool:
    """
    Verifies pixel-level motion between two sequential frames to reject identical
    or static photo submissions.
    """
    if img1 is None or img2 is None:
        return False
    try:
        g1 = cv2.cvtColor(cv2.resize(img1, (320, 240)), cv2.COLOR_BGR2GRAY)
        g2 = cv2.cvtColor(cv2.resize(img2, (320, 240)), cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(g1, g2)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        changed_pixels = cv2.countNonZero(thresh)
        return changed_pixels >= threshold
    except Exception as exc:
        logger.warning("[BIOMETRICS] Pixel motion liveness check failed: %s", exc)
        return False


def verify_head_turn_liveness(
    turn_analysis: FaceAnalysisResult,
    frontal_analysis: FaceAnalysisResult,
    min_yaw_shift: float = 0.055,
) -> bool:
    """
    Verifies genuine 3D head rotation between a head-turn frame and a frontal
    frame using bounded horizontal nose offsets within the face bounding box.
    """
    if not (turn_analysis.ok and frontal_analysis.ok):
        return False

    if not (0.36 <= frontal_analysis.yaw_ratio <= 0.64):
        return False

    yaw_delta = abs(turn_analysis.yaw_ratio - frontal_analysis.yaw_ratio)
    return yaw_delta >= min_yaw_shift


def verify_three_angle_geometry(
    front_analysis: FaceAnalysisResult,
    left_analysis: FaceAnalysisResult,
    right_analysis: FaceAnalysisResult,
    min_opposing_span: float = 0.11,
) -> bool:
    """
    Verifies that registration captures contain genuine left, center, and right
    3D head poses with opposing horizontal nose offsets around the frontal pose.
    """
    if not (front_analysis.ok and left_analysis.ok and right_analysis.ok):
        return False

    if not (0.36 <= front_analysis.yaw_ratio <= 0.64):
        return False

    left_delta = left_analysis.yaw_ratio - front_analysis.yaw_ratio
    right_delta = right_analysis.yaw_ratio - front_analysis.yaw_ratio

    # Left and right turns must deflect in opposite directions with sufficient angular span
    opposite_directions = (left_delta * right_delta) < 0
    total_span = abs(left_analysis.yaw_ratio - right_analysis.yaw_ratio)
    return opposite_directions and total_span >= min_opposing_span


def encrypt_encoding(encoding_array: np.ndarray) -> str:
    """
    Serializes a 128-D SFace numpy vector as versioned JSON and encrypts it
    with Fernet AES-128, returning a UTF-8 token string for LONGTEXT storage.
    """
    vec = np.asarray(encoding_array, dtype=np.float64).flatten()
    if vec.shape != (128,):
        raise ValueError(f"Expected 128-D facial vector, got shape {vec.shape}.")

    payload = json.dumps(
        {
            "engine": BIOMETRIC_ENGINE_VERSION,
            "vector": [round(float(v), 7) for v in vec],
        },
        separators=(",", ":"),
    ).encode("utf-8")

    cipher = _get_fernet()
    return cipher.encrypt(payload).decode("utf-8")


def decrypt_encoding(encrypted_data) -> Optional[np.ndarray]:
    """
    Decrypts a Fernet-encrypted JSON biometric template into a 128-D float64
    numpy array. Rejects invalid, corrupted, or legacy non-SFace tokens safely
    without invoking unsafe deserializers.
    """
    if not encrypted_data:
        return None

    try:
        cipher = _get_fernet()
        token = (
            encrypted_data.encode("utf-8")
            if isinstance(encrypted_data, str)
            else bytes(encrypted_data)
        )
        raw_bytes = cipher.decrypt(token)
        data = json.loads(raw_bytes.decode("utf-8"))

        if not isinstance(data, dict) or data.get("engine") != BIOMETRIC_ENGINE_VERSION:
            return None

        vector = np.asarray(data.get("vector"), dtype=np.float64).flatten()
        if vector.shape != (128,):
            return None
        return vector
    except (InvalidToken, ValueError, TypeError, json.JSONDecodeError) as exc:
        logger.warning("[BIOMETRICS] Ignored unreadable or legacy face template: %s", exc)
        return None


def is_sface_encoding(encoding_array) -> bool:
    """Returns True if the array is a valid unit-normalized 128-D SFace embedding."""
    if encoding_array is None:
        return False
    arr = np.asarray(encoding_array, dtype=np.float64).flatten()
    if arr.shape != (128,):
        return False
    norm = float(np.linalg.norm(arr))
    return abs(norm - 1.0) < 1e-2


# Compatibility alias preserved during incremental migration
is_opencv_encoding = is_sface_encoding