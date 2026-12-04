from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

YUNET_MODEL_PATH = Path(__file__).resolve().parents[1] / "assets" / "face_detection_yunet_2023mar.onnx"


@dataclass
class FaceBoxResult:
    face_index: int
    bbox: dict[str, float]  # Normalized {x, y, w, h} in [0, 1]
    landmarks: list[list[float]]
    det_score: float


def _detect_faces_sync(image_bytes: bytes) -> list[FaceBoxResult]:
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return []

    orig_h, orig_w = img.shape[:2]
    if orig_w <= 0 or orig_h <= 0:
        return []

    # Resize overly large images for fast ~20ms CPU inference while preserving aspect ratio
    max_side = 1024
    scale = 1.0
    proc = img
    if max(orig_w, orig_h) > max_side:
        scale = max_side / float(max(orig_w, orig_h))
        proc = cv2.resize(img, (int(orig_w * scale), int(orig_h * scale)), interpolation=cv2.INTER_AREA)

    proc_h, proc_w = proc.shape[:2]
    raw_boxes: list[tuple[float, float, float, float, list[list[float]], float]] = []

    if YUNET_MODEL_PATH.exists():
        detector = cv2.FaceDetectorYN.create(
            str(YUNET_MODEL_PATH),
            "",
            (proc_w, proc_h),
            score_threshold=0.55,
            nms_threshold=0.3,
            top_k=20,
        )
        _, faces = detector.detect(proc)
        if faces is not None:
            for row in faces:
                x, y, w, h = float(row[0]), float(row[1]), float(row[2]), float(row[3])
                score = float(row[14])
                lms: list[list[float]] = []
                for i in range(5):
                    lx = float(row[4 + i * 2]) / proc_w
                    ly = float(row[4 + i * 2 + 1]) / proc_h
                    lms.append([round(lx, 5), round(ly, 5)])
                nx = max(0.0, min(1.0, x / proc_w))
                ny = max(0.0, min(1.0, y / proc_h))
                nw = max(0.01, min(1.0 - nx, w / proc_w))
                nh = max(0.01, min(1.0 - ny, h / proc_h))
                if nw < 0.028 or nh < 0.028:
                    continue
                raw_boxes.append((nx, ny, nw, nh, lms, round(score, 4)))
    else:
        gray = cv2.cvtColor(proc, cv2.COLOR_BGR2GRAY)
        cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
        cascade = cv2.CascadeClassifier(cascade_path)
        rects = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(36, 36))
        for x, y, w, h in rects:
            nx = max(0.0, min(1.0, float(x) / proc_w))
            ny = max(0.0, min(1.0, float(y) / proc_h))
            nw = max(0.01, min(1.0 - nx, float(w) / proc_w))
            nh = max(0.01, min(1.0 - ny, float(h) / proc_h))
            raw_boxes.append((nx, ny, nw, nh, [], 0.85))

    # Sort strictly left-to-right (ascending x) to align 1-to-1 with ComfyUI ReActor input_faces_index
    raw_boxes.sort(key=lambda item: item[0])

    return [
        FaceBoxResult(
            face_index=idx,
            bbox={"x": round(nx, 5), "y": round(ny, 5), "w": round(nw, 5), "h": round(nh, 5)},
            landmarks=lms,
            det_score=score,
        )
        for idx, (nx, ny, nw, nh, lms, score) in enumerate(raw_boxes)
    ]


async def detect_faces_in_bytes(image_bytes: bytes) -> list[FaceBoxResult]:
    return await asyncio.to_thread(_detect_faces_sync, image_bytes)
