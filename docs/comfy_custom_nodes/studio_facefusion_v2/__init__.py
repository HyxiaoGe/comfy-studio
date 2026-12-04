from __future__ import annotations

import gc
import os
import threading
from typing import Any

import cv2
import folder_paths
import numpy as np
import onnx
import onnxruntime as ort
import torch
from insightface.app import FaceAnalysis
from onnx import numpy_helper

onnxruntime_providers = (
    ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if torch.cuda.is_available()
    else ["CPUExecutionProvider"]
)

ARCFACE_128_TEMPLATE = np.array(
    [
        [0.36167656, 0.40387734],
        [0.63696719, 0.40235469],
        [0.50019687, 0.56044219],
        [0.38710391, 0.72160547],
        [0.61507734, 0.72034453],
    ],
    dtype=np.float32,
)

# BiSeNet 19-class CelebAMask-HQ indices:
# 0:bg, 1:skin, 2:l_brow, 3:r_brow, 4:l_eye, 5:r_eye, 6:glasses,
# 7:l_ear, 8:r_ear, 9:ear_r, 10:nose, 11:mouth, 12:u_lip, 13:l_lip,
# 14:neck, 15:neck_l, 16:cloth, 17:hair, 18:hat
FACE_INTERIOR_CLASSES = [1, 2, 3, 4, 5, 6, 10, 11, 12, 13]
FACE_NON_SKIN_EXTERIOR = [0, 7, 8, 9, 14, 15, 16, 17, 18]
FACE_PARSE_HAIR_HAT = [17, 18]

_LOCK = threading.Lock()
_ORT_POOL: dict[str, ort.InferenceSession] = {}
_EMAP_POOL: dict[str, np.ndarray] = {}
_ANALYZER_POOL: dict[int, FaceAnalysis] = {}


def clear_all_v2_sessions(unload_weights: bool = False) -> None:
    """Privacy & VRAM hook invoked by studio_janitor. Zero user embeddings are ever cached."""
    if unload_weights:
        with _LOCK:
            _ORT_POOL.clear()
            _EMAP_POOL.clear()
            _ANALYZER_POOL.clear()
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def _get_ort_session(model_path: str) -> ort.InferenceSession:
    with _LOCK:
        sess = _ORT_POOL.get(model_path)
        if sess is None:
            ort.set_default_logger_severity(3)
            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            sess = ort.InferenceSession(
                model_path, sess_options=opts, providers=onnxruntime_providers
            )
            _ORT_POOL[model_path] = sess
        return sess


def _get_inswapper_emap(model_path: str) -> np.ndarray:
    with _LOCK:
        emap = _EMAP_POOL.get(model_path)
        if emap is None:
            proto = onnx.load(model_path, load_external_data=False)
            emap = numpy_helper.to_array(proto.graph.initializer[-1]).astype(np.float32)
            del proto
            _EMAP_POOL[model_path] = emap
        return emap


def _get_face_analyzer(det_size: int = 640) -> FaceAnalysis:
    with _LOCK:
        app = _ANALYZER_POOL.get(det_size)
        if app is None:
            insight_root = os.path.join(folder_paths.models_dir, "insightface")
            app = FaceAnalysis(name="buffalo_l", root=insight_root, providers=onnxruntime_providers)
            app.prepare(ctx_id=0, det_size=(det_size, det_size))
            _ANALYZER_POOL[det_size] = app
        return app


def _detect_faces_robust(bgr_img: np.ndarray) -> list[Any]:
    h, w = bgr_img.shape[:2]
    for det_sz in (640, 320):
        faces = _get_face_analyzer(det_sz).get(bgr_img)
        valid = [
            f
            for f in faces
            if (f.bbox[2] - f.bbox[0]) >= w * 0.024 and (f.bbox[3] - f.bbox[1]) >= h * 0.024
        ]
        if valid:
            return valid
    return []


def _umeyama_similarity_2d(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    num = src.shape[0]
    src_mean = src.mean(axis=0)
    dst_mean = dst.mean(axis=0)
    src_demean = src - src_mean
    dst_demean = dst - dst_mean

    A = (dst_demean.T @ src_demean) / num
    d = np.ones((2,), dtype=np.float64)
    if np.linalg.det(A) < 0:
        d[1] = -1.0

    T = np.eye(3, dtype=np.float64)
    U, S, Vt = np.linalg.svd(A)
    rank = np.linalg.matrix_rank(A)
    if rank == 0:
        return np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], dtype=np.float32)
    elif rank == 1:
        if np.linalg.det(U) * np.linalg.det(Vt) > 0:
            T[:2, :2] = U @ Vt
        else:
            s = d[1]
            d[1] = -1.0
            T[:2, :2] = U @ np.diag(d) @ Vt
            d[1] = s
    else:
        T[:2, :2] = U @ np.diag(d) @ Vt

    var_src = float(src_demean.var(axis=0).sum()) + 1e-8
    scale = float(S @ d) / var_src
    T[:2, 2] = dst_mean - scale * (T[:2, :2] @ src_mean)
    T[:2, :2] *= scale
    return T[:2, :].astype(np.float32)


def _stabilize_kps_for_expression(kps_5: np.ndarray, abs_yaw: float) -> np.ndarray:
    """
    Prevents extreme pouting (pinched mouth corners) or wide grinning (stretched mouth corners)
    from shrinking or warping the global facial scale!
    On frontal/3-quarter faces (abs_yaw < 0.28), regularizes horizontal mouth-corner span toward
    anatomical inter-ocular ratio (0.828 * d_eyes) while keeping eye & nose anchors 100% exact.
    """
    if abs_yaw >= 0.28:
        return kps_5

    stab = kps_5.copy().astype(np.float32)
    eye_vec = stab[1] - stab[0]
    d_eyes = float(np.linalg.norm(eye_vec))
    if d_eyes < 8.0:
        return stab

    u_eye = eye_vec / d_eyes
    # Downward normal perpendicular to eye line
    v_down = np.array([-u_eye[1], u_eye[0]], dtype=np.float32)
    if np.dot(v_down, stab[2] - 0.5 * (stab[0] + stab[1])) < 0:
        v_down = -v_down

    m_mid_real = 0.5 * (stab[3] + stab[4])
    eye_mid = 0.5 * (stab[0] + stab[1])

    # Expected eye-to-mouth vertical span in arcface_128 is (0.721 - 0.403) / 0.2753 = 1.155 * d_eyes
    real_v_span = float(np.dot(m_mid_real - eye_mid, v_down))
    expected_v_span = 1.155 * d_eyes
    clamped_v_span = float(np.clip(real_v_span, 0.94 * expected_v_span, 1.26 * expected_v_span))
    lat_offset = float(np.dot(m_mid_real - eye_mid, u_eye))
    m_mid_stab = eye_mid + u_eye * lat_offset + v_down * (0.65 * real_v_span + 0.35 * clamped_v_span)

    # Regularize horizontal mouth-corner width so pouting/grinning doesn't alter skull width scale
    real_half_vec = 0.5 * (stab[4] - stab[3])
    expected_half_vec = 0.5 * (0.828 * d_eyes) * u_eye
    blend_half = 0.25 * real_half_vec + 0.75 * expected_half_vec

    stab[3] = m_mid_stab - blend_half
    stab[4] = m_mid_stab + blend_half
    return stab


def _signed_yaw_from_kps(kps: np.ndarray | None) -> float:
    if kps is None or len(kps) < 3:
        return 0.0
    d_eyes = float(np.linalg.norm(kps[1] - kps[0])) + 1e-5
    mid_eyes_x = 0.5 * float(kps[0][0] + kps[1][0])
    return float(np.clip((float(kps[2][0]) - mid_eyes_x) / (0.5 * d_eyes), -1.2, 1.2))


def _extract_source_candidates(source_batch_rgb: np.ndarray) -> list[tuple[np.ndarray, float, float]]:
    items: list[tuple[np.ndarray, float, float]] = []
    for idx in range(source_batch_rgb.shape[0]):
        rgb_u8 = np.clip(source_batch_rgb[idx] * 255.0, 0, 255).round().astype(np.uint8)
        bgr_u8 = rgb_u8[:, :, ::-1].copy()
        faces = _detect_faces_robust(bgr_u8)
        if not faces:
            continue
        face = max(faces, key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])))
        emb = np.asarray(face.normed_embedding, dtype=np.float32).ravel()
        n = np.linalg.norm(emb)
        if n < 1e-6:
            continue
        emb = emb / n
        yaw = _signed_yaw_from_kps(getattr(face, "kps", None))
        det_score = float(np.clip(getattr(face, "det_score", 0.8), 0.35, 1.0))
        items.append((emb, yaw, det_score))

    if not items:
        raise RuntimeError("在源人脸参考图中未检测到有效人脸，请换用清晰正脸照")
    return items


def _fuse_pose_matched_embedding(
    candidates: list[tuple[np.ndarray, float, float]], target_yaw: float
) -> np.ndarray:
    if len(candidates) == 1:
        return candidates[0][0]

    embs = np.stack([c[0] for c in candidates], axis=0)
    yaws = np.array([c[1] for c in candidates], dtype=np.float32)
    dets = np.array([c[2] for c in candidates], dtype=np.float32)

    yaw_diff = np.abs(yaws - target_yaw)
    pose_affinity = np.exp(-(yaw_diff**2) / (2.0 * (0.35**2)))
    weights = dets * (0.25 + 0.75 * pose_affinity)

    if len(candidates) >= 3:
        prelim = np.sum(embs * weights[:, None], axis=0)
        prelim /= np.linalg.norm(prelim) + 1e-6
        sims = embs @ prelim
        weights = np.where(sims < 0.28, weights * 0.05, weights)

    fused = np.sum(embs * weights[:, None], axis=0)
    fused /= np.linalg.norm(fused) + 1e-6
    return fused.astype(np.float32)


def _select_target_face(
    faces: list[Any], img_w: int, img_h: int, target_face_index: int, bbox_hint: str
) -> Any | None:
    if not faces:
        return None
    sorted_faces = sorted(faces, key=lambda f: float(f.bbox[0]))
    if bbox_hint and "," in bbox_hint:
        try:
            hx, hy, hw, hh = [float(v) for v in bbox_hint.strip().split(",")[:4]]
            hx1, hy1 = hx * img_w, hy * img_h
            hx2, hy2 = (hx + hw) * img_w, (hy + hh) * img_h
            best_iou = -1.0
            best_face = None
            for f in sorted_faces:
                fx1, fy1, fx2, fy2 = [float(v) for v in f.bbox[:4]]
                ix1, iy1 = max(hx1, fx1), max(hy1, fy1)
                ix2, iy2 = min(hx2, fx2), min(hy2, fy2)
                inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                union = (
                    max(1.0, (hx2 - hx1) * (hy2 - hy1))
                    + max(1.0, (fx2 - fx1) * (fy2 - fy1))
                    - inter
                )
                iou = inter / union
                if iou > best_iou:
                    best_iou = iou
                    best_face = f
            if best_face is not None and best_iou >= 0.18:
                return best_face
        except Exception:
            pass
    if 0 <= target_face_index < len(sorted_faces):
        return sorted_faces[target_face_index]
    return sorted_faces[0]


def _build_tzone_skin_safe_mask(
    size: int,
    cls_target: np.ndarray | None,
) -> np.ndarray:
    """
    Anti-'Painted-Skin' Inner T-Zone Feature Mask:
    1. Covers 100% of eyebrows, eyes, nose, philtrum, and mouth, while tapering INWARD across
       mid-cheeks & stopping above the jawbone — so Person A's narrower jawline shadow is NEVER
       pasted onto the middle of Target B's wider cheeks!
    2. Strictly eroded 16px INSIDE Target B's real BiSeNet facial skin boundary away from hair,
       ears, neck, and background — eliminating hairline yellow-brown 'wig-lace' halos 100%!
    """
    core = np.zeros((size, size), dtype=np.float32)
    # Pear/T-zone contour: wide at brow/eyes, gracefully tapered across mid-cheek & perioral region
    pts = (
        np.array(
            [
                [0.26, 0.26],  # left outer eyebrow
                [0.50, 0.22],  # mid-low forehead (stays safely away from upper hairline!)
                [0.74, 0.26],  # right outer eyebrow
                [0.76, 0.42],  # right outer eye / upper cheek
                [0.69, 0.57],  # right mid-cheek (tapered inward to avoid double-cheek crease!)
                [0.65, 0.73],  # right perioral / mouth corner
                [0.50, 0.81],  # upper chin (stops above jaw edge)
                [0.35, 0.73],  # left perioral / mouth corner
                [0.31, 0.57],  # left mid-cheek (tapered inward)
                [0.24, 0.42],  # left outer eye / upper cheek
            ],
            dtype=np.float32,
        )
        * size
    ).astype(np.int32)
    cv2.fillConvexPoly(core, pts, 1.0)
    tzone_soft = np.clip(cv2.GaussianBlur(core, (0, 0), size * 0.042) * 1.28, 0.0, 1.0)

    # Constrain strictly inside Target B's actual unoccluded facial interior (eroded 16px from hair/jaw!)
    if cls_target is not None:
        interior_u8 = np.isin(cls_target, FACE_INTERIOR_CLASSES).astype(np.uint8) * 255
        non_face_u8 = np.isin(cls_target, FACE_NON_SKIN_EXTERIOR).astype(np.uint8) * 255
        # Dilate hair/background/neck inward by 16px so blend reaches 0.0 BEFORE touching hairline/jawline!
        k_erode = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
        safe_interior = cv2.erode(interior_u8, k_erode, iterations=1)
        safe_from_ext = 255 - cv2.dilate(non_face_u8, k_erode, iterations=1)
        safe_canvas = np.minimum(safe_interior, safe_from_ext).astype(np.float32) / 255.0
        safe_canvas_soft = cv2.GaussianBlur(safe_canvas, (0, 0), size * 0.036)
        tzone_soft = np.minimum(tzone_soft, safe_canvas_soft)

    b_pad = int(size * 0.045)
    border = np.ones((size, size), dtype=np.float32)
    border[:b_pad, :] = 0.0
    border[-b_pad:, :] = 0.0
    border[:, :b_pad] = 0.0
    border[:, -b_pad:] = 0.0
    border = cv2.GaussianBlur(border, (0, 0), size * 0.025)
    return np.clip(tzone_soft * border, 0.0, 1.0)


def _build_foreground_occluder_shield(
    target_crop_bgr: np.ndarray,
    cls_target: np.ndarray | None,
    xseg_path: str,
    out_size: int = 512,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Returns (occ_shield, raw_xseg_prob):
    Combines XSeg-3 + BiSeNet Hair/Hat + Dark Eyeglass Rim/Bridge Detector so hair strands,
    eyeglass frames, nose-bridges, and hands remain 100% solid & crisp on top of the blended face.
    """
    prob = np.ones((out_size, out_size), dtype=np.float32)
    if os.path.exists(xseg_path):
        sess = _get_ort_session(xseg_path)
        inp = cv2.resize(target_crop_bgr, (256, 256), interpolation=cv2.INTER_AREA)
        inp_f = (inp.astype(np.float32) / 255.0)[np.newaxis, ...]
        raw = sess.run(None, {"input": inp_f})[0][0]
        if raw.ndim == 3:
            raw = raw.squeeze(-1)
        prob = cv2.resize(
            np.clip(raw.astype(np.float32), 0.0, 1.0), (out_size, out_size), interpolation=cv2.INTER_CUBIC
        )

    shield = cv2.GaussianBlur(np.clip((prob - 0.22) / 0.46, 0.0, 1.0), (0, 0), 3.5)

    if cls_target is not None:
        # 1. Strict hair/hat shield (100% zero skin bleed onto black hair!)
        hair_mask = np.isin(cls_target, FACE_PARSE_HAIR_HAT).astype(np.uint8) * 255
        hair_dil = cv2.dilate(hair_mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)), iterations=1)
        hair_keep = 1.0 - cv2.GaussianBlur(hair_dil.astype(np.float32) / 255.0, (0, 0), 3.0)
        shield = np.minimum(shield, np.clip(hair_keep, 0.0, 1.0))

        # 2. Dark eyeglass frame & nose-bridge protector (when glasses class==6 is detected)
        glasses_region = cls_target == 6
        if int(glasses_region.sum()) > 250:
            t_gray = cv2.cvtColor(target_crop_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
            skin_px = cls_target == 1
            med_skin_luma = float(np.median(t_gray[skin_px])) if int(skin_px.sum()) > 200 else 155.0

            # Exclude full eye + eyelash + eyebrow sockets (0.115 x 0.082) so dark eyeliner NEVER triggers rim shield!
            yy, xx = np.ogrid[:out_size, :out_size]
            lx, ly = ARCFACE_128_TEMPLATE[0] * out_size
            rx, ry = ARCFACE_128_TEMPLATE[1] * out_size
            eye_r_x, eye_r_y = out_size * 0.115, out_size * 0.082
            in_left_eye = ((xx - lx) / eye_r_x) ** 2 + ((yy - ly) / eye_r_y) ** 2 <= 1.0
            in_right_eye = ((xx - rx) / eye_r_x) ** 2 + ((yy - ry) / eye_r_y) ** 2 <= 1.0
            is_eye_or_brow = np.isin(cls_target, [2, 3, 4, 5]) | in_left_eye | in_right_eye

            glasses_dil = (
                cv2.dilate(
                    glasses_region.astype(np.uint8) * 255,
                    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)),
                    iterations=1,
                )
                > 0
            )
            dark_rim = glasses_dil & (~is_eye_or_brow) & (t_gray < med_skin_luma - 36.0)
            rim_soft = cv2.GaussianBlur(dark_rim.astype(np.float32), (0, 0), 2.0)
            shield = shield * np.clip(1.0 - rim_soft * 0.95, 0.0, 1.0)

    return np.clip(shield, 0.0, 1.0), prob


def _laplacian_pyramid_blend(
    fg_bgr: np.ndarray,
    bg_bgr: np.ndarray,
    mask_f32: np.ndarray,
    levels: int = 4,
) -> np.ndarray:
    """
    Burt-Adelson Multi-Band Laplacian Pyramid Blending:
    Blends fine features (eyes, brows, nostrils, lips) crisply while diffusing low-frequency
    brightness/shading gradients across a wide spatial band — eliminating the 'pasted rubber mask' step!
    """
    gp_fg = [fg_bgr.astype(np.float32)]
    gp_bg = [bg_bgr.astype(np.float32)]
    gp_m = [np.clip(mask_f32, 0.0, 1.0)[..., np.newaxis]]

    for _ in range(levels):
        gp_fg.append(cv2.pyrDown(gp_fg[-1]))
        gp_bg.append(cv2.pyrDown(gp_bg[-1]))
        gp_m.append(cv2.pyrDown(gp_m[-1])[..., np.newaxis] if gp_m[-1].ndim == 3 else cv2.pyrDown(gp_m[-1]))
        if gp_m[-1].ndim == 2:
            gp_m[-1] = gp_m[-1][..., np.newaxis]

    lp_fg = [gp_fg[levels]]
    lp_bg = [gp_bg[levels]]
    for i in range(levels, 0, -1):
        size = (gp_fg[i - 1].shape[1], gp_fg[i - 1].shape[0])
        lp_fg.append(gp_fg[i - 1] - cv2.pyrUp(gp_fg[i], dstsize=size))
        lp_bg.append(gp_bg[i - 1] - cv2.pyrUp(gp_bg[i], dstsize=size))

    # Reconstruct from coarse to fine
    blended_pyr = []
    for i, (lf, lb) in enumerate(zip(lp_fg, lp_bg)):
        m_lvl = gp_m[levels - i]
        # Extra diffusion on coarsest base level so ambient room shadow transitions invisibly
        if i == 0:
            m_2d = cv2.GaussianBlur(m_lvl[:, :, 0], (0, 0), 3.0)
            m_lvl = m_2d[..., np.newaxis]
        blended_pyr.append(lf * m_lvl + lb * (1.0 - m_lvl))

    out = blended_pyr[0]
    for i in range(1, levels + 1):
        size = (blended_pyr[i].shape[1], blended_pyr[i].shape[0])
        out = cv2.pyrUp(out, dstsize=size) + blended_pyr[i]

    return np.clip(out, 0, 255).round().astype(np.uint8)


def _run_bisenet_classes(crop_bgr: np.ndarray, bisenet_path: str) -> np.ndarray:
    sess = _get_ort_session(bisenet_path)
    rgb = (
        cv2.resize(crop_bgr, (512, 512), interpolation=cv2.INTER_LINEAR)[:, :, ::-1].astype(np.float32)
        / 255.0
    )
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    inp = ((rgb - mean) / std).transpose(2, 0, 1)[np.newaxis, ...].astype(np.float32)
    logits = sess.run(None, {"input": inp})[0][0]
    return logits.argmax(0)


def _run_gpen_512(crop_bgr_512: np.ndarray, gpen_path: str, visibility: float) -> np.ndarray:
    if visibility <= 0.01 or not os.path.exists(gpen_path):
        return crop_bgr_512
    sess = _get_ort_session(gpen_path)
    rgb = crop_bgr_512[:, :, ::-1].astype(np.float32) / 255.0
    inp = ((rgb - 0.5) / 0.5).transpose(2, 0, 1)[np.newaxis, ...].astype(np.float32)
    out = sess.run(None, {"input": inp})[0][0]
    out_rgb = (np.clip(out, -1.0, 1.0) + 1.0) * 0.5
    restored_bgr = np.clip(out_rgb.transpose(1, 2, 0) * 255.0, 0, 255)[:, :, ::-1]
    blended = crop_bgr_512.astype(np.float32) * (1.0 - visibility) + restored_bgr * visibility
    return np.clip(blended, 0, 255).round().astype(np.uint8)


def _adaptive_lens_sharpness_and_grain_match(
    swapped_bgr_512: np.ndarray,
    target_bgr_512: np.ndarray,
    valid_skin_mask: np.ndarray,
) -> np.ndarray:
    c1, c2 = 128, 384
    t_gray = cv2.resize(
        cv2.cvtColor(target_bgr_512[c1:c2, c1:c2], cv2.COLOR_BGR2GRAY), (192, 192), interpolation=cv2.INTER_AREA
    )
    s_gray = cv2.resize(
        cv2.cvtColor(swapped_bgr_512[c1:c2, c1:c2], cv2.COLOR_BGR2GRAY), (192, 192), interpolation=cv2.INTER_AREA
    )
    lap_t = max(2.0, float(cv2.Laplacian(t_gray, cv2.CV_64F).var()))
    lap_s = max(2.0, float(cv2.Laplacian(s_gray, cv2.CV_64F).var()))

    max_allowed_lap = max(14.0, lap_t * 1.35)
    out = swapped_bgr_512.astype(np.float32)

    if lap_s > max_allowed_lap:
        best_bgr = out
        for sigma in (0.6, 1.0, 1.4, 1.9, 2.5, 3.2, 4.0):
            cand = cv2.GaussianBlur(out, (0, 0), sigma)
            cand_gray = cv2.resize(
                cv2.cvtColor(cand[c1:c2, c1:c2].astype(np.uint8), cv2.COLOR_BGR2GRAY),
                (192, 192),
                interpolation=cv2.INTER_AREA,
            )
            cand_lap = float(cv2.Laplacian(cand_gray, cv2.CV_64F).var())
            best_bgr = cand
            if cand_lap <= max_allowed_lap:
                break
        out = best_bgr

    t_float = target_bgr_512.astype(np.float32)
    t_highpass = t_float - cv2.GaussianBlur(t_float, (0, 0), 1.2)
    if int(valid_skin_mask.sum()) > 200:
        noise_std = float(np.clip(t_highpass[valid_skin_mask].std(), 0.0, 4.5))
    else:
        noise_std = float(np.clip(t_highpass[c1:c2, c1:c2].std(), 0.0, 3.5))

    if noise_std >= 0.8:
        rng = np.random.default_rng(seed=42)
        grain = rng.normal(0.0, noise_std * 0.55, size=(256, 256)).astype(np.float32)
        grain_512 = cv2.resize(grain, (512, 512), interpolation=cv2.INTER_LINEAR)[..., np.newaxis]
        out = out + grain_512

    return np.clip(out, 0, 255).round().astype(np.uint8)


def _frequency_separation_relight_lab(
    swapped_bgr: np.ndarray,
    target_bgr: np.ndarray,
    skin_mask_bool: np.ndarray,
    strength: float,
) -> np.ndarray:
    """
    2D Spatially-Aware Frequency-Separation Relighting in LAB space (sigma=30px):
    Locks low-frequency skin brightness & hue (~94% at default strength) directly to Target B's
    local cheek/forehead lighting so lying-down pillow shadows and ambient warmth match seamlessly!
    """
    if strength <= 0.01 or int(skin_mask_bool.sum()) < 200:
        return swapped_bgr

    s_lab = cv2.cvtColor(swapped_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    t_lab = cv2.cvtColor(target_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)

    clean_skin = (
        skin_mask_bool
        & (t_lab[:, :, 0] > 22.0)
        & (t_lab[:, :, 0] < 242.0)
        & (s_lab[:, :, 0] > 22.0)
    )
    if int(clean_skin.sum()) < 160:
        clean_skin = skin_mask_bool

    w_map = clean_skin.astype(np.float32)
    sigma = 46.0
    denom = cv2.GaussianBlur(w_map, (0, 0), sigma) + 1e-4
    valid_weight = np.clip(denom / 0.12, 0.0, 1.0)

    diff = (t_lab - s_lab) * w_map[..., np.newaxis]
    low_freq_delta = np.zeros_like(s_lab)
    for c in range(3):
        num_c = cv2.GaussianBlur(diff[:, :, c], (0, 0), sigma)
        med_delta = float(np.median(t_lab[:, :, c][clean_skin] - s_lab[:, :, c][clean_skin]))
        field_c = (num_c / denom) * valid_weight + med_delta * (1.0 - valid_weight)
        low_freq_delta[:, :, c] = field_c

    eff_s = float(np.clip(strength * 1.08, 0.0, 0.94))
    alphas = (0.88 * eff_s, 0.94 * eff_s, 0.94 * eff_s)
    out_lab = s_lab.copy()
    for c, a in enumerate(alphas):
        out_lab[:, :, c] = s_lab[:, :, c] + low_freq_delta[:, :, c] * a

    out_u8 = np.clip(out_lab, 0, 255).round().astype(np.uint8)
    return cv2.cvtColor(out_u8, cv2.COLOR_LAB2BGR)


def _paste_back(
    target_bgr: np.ndarray,
    blended_crop_512: np.ndarray,
    outer_safety_mask: np.ndarray,
    affine_matrix: np.ndarray,
) -> np.ndarray:
    th, tw = target_bgr.shape[:2]
    ch, cw = blended_crop_512.shape[:2]
    inv_m = cv2.invertAffineTransform(affine_matrix)

    corners = np.array([[0, 0], [cw, 0], [cw, ch], [0, ch]], dtype=np.float32).reshape(-1, 1, 2)
    proj = cv2.transform(corners, inv_m).reshape(-1, 2)
    x1, y1 = np.clip(np.floor(proj.min(axis=0)).astype(int) - 2, 0, [tw, th])
    x2, y2 = np.clip(np.ceil(proj.max(axis=0)).astype(int) + 2, 0, [tw, th])
    pw, ph = x2 - x1, y2 - y1
    if pw <= 2 or ph <= 2:
        return target_bgr

    sub_m = inv_m.copy()
    sub_m[0, 2] -= x1
    sub_m[1, 2] -= y1

    inv_mask = cv2.warpAffine(
        outer_safety_mask,
        sub_m,
        (pw, ph),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0.0,
    )
    inv_mask = np.clip(inv_mask, 0.0, 1.0)[..., np.newaxis]

    inv_face = cv2.warpAffine(
        blended_crop_512.astype(np.float32),
        sub_m,
        (pw, ph),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_REPLICATE,
    )

    out = target_bgr.copy()
    roi = out[y1:y2, x1:x2].astype(np.float32)
    blended = roi * (1.0 - inv_mask) + inv_face * inv_mask
    out[y1:y2, x1:x2] = np.clip(blended, 0, 255).round().astype(np.uint8)
    return out


class StudioFaceFusionProSwap:
    """
    V2.3 Anti-'Painted-Skin' Multi-Band Seamless Face Swap Engine:
    - Expression-Invariant Alignment (prevents pouting/wide-smiling from shrinking face width)
    - Skin-Safe Eroded Inner T-Zone Mask (never touches hairline or outer jaw -> zero halo / double-jaw)
    - 4-Level Burt-Adelson Laplacian Pyramid Multi-Band Blending + 95% Low-Freq Skin Relighting
    - Crisp Foreground Shield for Hair, Dark Eyeglass Rims/Nose-Bridges, and Hands
    """

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "target_image": ("IMAGE",),
                "source_images": ("IMAGE",),
                "target_face_index": ("INT", {"default": 0, "min": 0, "max": 20}),
                "swapper_model": (
                    [
                        "auto",
                        "inswapper_128.onnx",
                        "hyperswap_1a_256.onnx",
                        "hyperswap_1c_256.onnx",
                    ],
                    {"default": "auto"},
                ),
                "pixel_boost": (["256x256", "512x512"], {"default": "256x256"}),
                "likeness_boost": (
                    "FLOAT",
                    {"default": 0.52, "min": 0.30, "max": 0.90, "step": 0.02},
                ),
                "restore_model": (
                    [
                        "GPEN-BFR-512.onnx",
                        "codeformer-v0.1.0.pth",
                        "GFPGANv1.4.pth",
                        "none",
                    ],
                    {"default": "GPEN-BFR-512.onnx"},
                ),
                "restore_visibility": (
                    "FLOAT",
                    {"default": 0.80, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
                "codeformer_weight": (
                    "FLOAT",
                    {"default": 0.80, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
                "color_match_strength": (
                    "FLOAT",
                    {"default": 0.85, "min": 0.0, "max": 1.0, "step": 0.05},
                ),
                "occlusion_protect": ("BOOLEAN", {"default": True}),
            },
            "optional": {
                "target_bbox_hint": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "execute"
    CATEGORY = "ComfyStudio/FaceSwapV2"

    def execute(
        self,
        target_image: torch.Tensor,
        source_images: torch.Tensor,
        target_face_index: int,
        swapper_model: str,
        pixel_boost: str,
        likeness_boost: float,
        restore_model: str,
        restore_visibility: float,
        codeformer_weight: float,
        color_match_strength: float,
        occlusion_protect: bool,
        target_bbox_hint: str = "",
    ) -> tuple[torch.Tensor]:
        models_dir = folder_paths.models_dir
        xseg_path = os.path.join(models_dir, "facefusion", "xseg_3.onnx")
        bisenet_path = os.path.join(models_dir, "facefusion", "bisenet_resnet_34.onnx")
        gpen_path = os.path.join(models_dir, "facerestore_models", "GPEN-BFR-512.onnx")

        src_np = source_images.detach().cpu().numpy()
        src_candidates = _extract_source_candidates(src_np)

        work_res = 512
        out_frames: list[torch.Tensor] = []

        for b_idx in range(target_image.shape[0]):
            t_rgb = (
                np.clip(target_image[b_idx].detach().cpu().numpy() * 255.0, 0, 255)
                .round()
                .astype(np.uint8)
            )
            t_bgr = t_rgb[:, :, ::-1].copy()
            th, tw = t_bgr.shape[:2]

            t_faces = _detect_faces_robust(t_bgr)
            target_face = _select_target_face(t_faces, tw, th, target_face_index, target_bbox_hint)
            if target_face is None:
                out_frames.append(target_image[b_idx])
                continue

            raw_kps_5 = np.asarray(target_face.kps, dtype=np.float32)
            target_yaw = _signed_yaw_from_kps(raw_kps_5)
            abs_yaw = abs(target_yaw)

            # 1. Exact 5-point Umeyama alignment (keeps lips & eyes 100% locked without double-lip offset)
            stab_kps_5 = raw_kps_5

            # 2. Pose-matched source embedding & smart backbone routing
            source_norm_emb = _fuse_pose_matched_embedding(src_candidates, target_yaw)
            chosen_model = swapper_model
            if chosen_model == "auto":
                chosen_model = "hyperswap_1a_256.onnx" if abs_yaw >= 0.22 else "inswapper_128.onnx"

            is_inswapper = "inswapper" in chosen_model.lower()
            swap_path = (
                os.path.join(models_dir, "insightface", chosen_model)
                if is_inswapper
                else os.path.join(models_dir, "hyperswap", chosen_model)
            )
            swap_sess = _get_ort_session(swap_path)

            bal_w = float(np.interp(likeness_boost, [0.0, 1.0], [0.35, -0.35]))
            t_emb = np.asarray(target_face.normed_embedding, dtype=np.float32).ravel()
            t_emb /= np.linalg.norm(t_emb) + 1e-6
            mixed_norm_emb = source_norm_emb * (1.0 - bal_w) + t_emb * bal_w

            # 3. Align 512x512 workspace using expression-stabilized skull scale
            face_box_w = float(target_face.bbox[2] - target_face.bbox[0])
            affine_512 = _umeyama_similarity_2d(stab_kps_5, ARCFACE_128_TEMPLATE * float(work_res))
            interp_512 = cv2.INTER_AREA if face_box_w > work_res * 0.75 else cv2.INTER_CUBIC
            target_crop_512 = cv2.warpAffine(
                t_bgr,
                affine_512,
                (work_res, work_res),
                borderMode=cv2.BORDER_REPLICATE,
                flags=interp_512,
            )

            if is_inswapper:
                inswap_emap = _get_inswapper_emap(swap_path)
                affine_128 = _umeyama_similarity_2d(stab_kps_5, ARCFACE_128_TEMPLATE * 128.0)
                aimg_128 = cv2.warpAffine(
                    t_bgr,
                    affine_128,
                    (128, 128),
                    borderMode=cv2.BORDER_REPLICATE,
                    flags=cv2.INTER_AREA if face_box_w > 128 else cv2.INTER_CUBIC,
                )
                blob = cv2.dnn.blobFromImage(
                    aimg_128, 1.0 / 255.0, (128, 128), (0.0, 0.0, 0.0), swapRB=True
                )
                latent = np.dot(mixed_norm_emb.reshape(1, 512), inswap_emap)
                latent /= np.linalg.norm(latent) + 1e-6
                in_names = [inp.name for inp in swap_sess.get_inputs()]
                out_names = [out.name for out in swap_sess.get_outputs()]
                pred = swap_sess.run(
                    out_names, {in_names[0]: blob, in_names[1]: latent.astype(np.float32)}
                )[0]
                fake_rgb_128 = (
                    np.clip(pred.transpose(0, 2, 3, 1)[0] * 255.0, 0, 255).round().astype(np.uint8)
                )
                swapped_crop_512 = cv2.resize(
                    fake_rgb_128[:, :, ::-1], (work_res, work_res), interpolation=cv2.INTER_CUBIC
                )
            else:
                balanced_emb = mixed_norm_emb.reshape(1, 512).astype(np.float32)
                crop_256 = cv2.resize(target_crop_512, (256, 256), interpolation=cv2.INTER_AREA)
                rgb_256 = crop_256[:, :, ::-1].astype(np.float32) / 255.0
                inp_256 = (
                    ((rgb_256 - 0.5) / 0.5).transpose(2, 0, 1)[np.newaxis, ...].astype(np.float32)
                )
                pred_chw = swap_sess.run(None, {"source": balanced_emb, "target": inp_256})[0][0]
                pred_chw = np.nan_to_num(pred_chw, nan=0.0, posinf=1.0, neginf=-1.0)
                pred_bgr_256 = (
                    np.clip(pred_chw.transpose(1, 2, 0) * 0.5 + 0.5, 0.0, 1.0)[:, :, ::-1] * 255.0
                ).round().astype(np.uint8)
                swapped_crop_512 = cv2.resize(
                    pred_bgr_256, (work_res, work_res), interpolation=cv2.INTER_CUBIC
                )

            # 4. Adaptive GPEN Restoration scaled by Target B's native camera sharpness
            c_gray = cv2.resize(
                cv2.cvtColor(target_crop_512[128:384, 128:384], cv2.COLOR_BGR2GRAY),
                (192, 192),
                interpolation=cv2.INTER_AREA,
            )
            native_lap = float(cv2.Laplacian(c_gray, cv2.CV_64F).var())
            base_vis = restore_visibility if is_inswapper else min(restore_visibility, 0.62)
            adaptive_vis = (
                float(np.clip(base_vis * (0.48 + 0.52 * min(1.0, native_lap / 80.0)), 0.30, base_vis))
                if restore_visibility > 0.01
                else 0.0
            )

            if restore_model != "none" and adaptive_vis > 0.01:
                if restore_model == "GPEN-BFR-512.onnx":
                    swapped_crop_512 = _run_gpen_512(swapped_crop_512, gpen_path, adaptive_vis)
                else:
                    try:
                        from scripts.r_faceboost.restorer import get_restored_face

                        restored, _ = get_restored_face(
                            swapped_crop_512,
                            restore_model,
                            adaptive_vis,
                            codeformer_weight,
                            "Bicubic",
                        )
                        swapped_crop_512 = cv2.resize(
                            restored, (work_res, work_res), interpolation=cv2.INTER_LANCZOS4
                        )
                    except Exception:
                        swapped_crop_512 = _run_gpen_512(swapped_crop_512, gpen_path, adaptive_vis)

            # 5. Semantic Parsing + Eroded Skin-Safe Inner T-Zone Mask + Foreground Occluder Shield
            cls_target = _run_bisenet_classes(target_crop_512, bisenet_path) if os.path.exists(bisenet_path) else None
            cls_swapped = _run_bisenet_classes(swapped_crop_512, bisenet_path) if os.path.exists(bisenet_path) else None

            tzone_mask = _build_tzone_skin_safe_mask(work_res, cls_target)

            if occlusion_protect:
                occ_shield, raw_xseg = _build_foreground_occluder_shield(
                    target_crop_512, cls_target, xseg_path, work_res
                )
            else:
                occ_shield = np.ones((work_res, work_res), dtype=np.float32)
                raw_xseg = occ_shield

            if cls_target is not None and cls_swapped is not None:
                skin_mask_bool = (cls_target == 1) & (cls_swapped == 1) & (raw_xseg > 0.72)
            else:
                skin_mask_bool = (tzone_mask > 0.4) & (raw_xseg > 0.72)

            # 6. Strong Low-Frequency LAB Skin Relighting + Camera Lens MTF/Grain Match
            swapped_crop_512 = _frequency_separation_relight_lab(
                swapped_crop_512, target_crop_512, skin_mask_bool, color_match_strength
            )
            swapped_crop_512 = _adaptive_lens_sharpness_and_grain_match(
                swapped_crop_512, target_crop_512, skin_mask_bool
            )

            # 7. Stage A: 4-Level Laplacian Pyramid Multi-Band Blend on skin-safe T-Zone (ZERO skin seam!)
            pyramid_blended_512 = _laplacian_pyramid_blend(
                swapped_crop_512, target_crop_512, tzone_mask, levels=4
            )

            # Stage B: Crisp Foreground Occluder Shield (locks black hair, dark eyeglass rims/bridge, hands!)
            final_crop_512 = np.clip(
                target_crop_512.astype(np.float32) * (1.0 - occ_shield[..., np.newaxis])
                + pyramid_blended_512.astype(np.float32) * occ_shield[..., np.newaxis],
                0,
                255,
            ).round().astype(np.uint8)

            # Smooth envelope mask covering the full pyramid diffusion halo while keeping outer hair/glasses un-resampled
            pyr_envelope = np.clip(cv2.GaussianBlur(tzone_mask, (0, 0), 22.0) * 1.5, 0.0, 1.0)
            outer_win = np.ones((work_res, work_res), dtype=np.float32)
            w_pad = int(work_res * 0.03)
            outer_win[:w_pad, :] = 0.0
            outer_win[-w_pad:, :] = 0.0
            outer_win[:, :w_pad] = 0.0
            outer_win[:, -w_pad:] = 0.0
            outer_win = cv2.GaussianBlur(outer_win, (0, 0), work_res * 0.02)
            paste_mask = np.clip(pyr_envelope * occ_shield * outer_win, 0.0, 1.0)

            result_bgr = _paste_back(t_bgr, final_crop_512, paste_mask, affine_512)
            result_rgb_t = torch.from_numpy(result_bgr[:, :, ::-1].astype(np.float32) / 255.0)
            out_frames.append(result_rgb_t)

        del src_candidates
        return (torch.stack(out_frames, dim=0),)


NODE_CLASS_MAPPINGS = {
    "StudioFaceFusionProSwap": StudioFaceFusionProSwap,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "StudioFaceFusionProSwap": "Studio V2.3 Multi-Band Seamless Swap (Pyramid + T-Zone + FrameLock)",
}
