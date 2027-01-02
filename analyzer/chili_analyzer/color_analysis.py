from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from chili_analyzer.config import AnalyzerConfig
from chili_analyzer.spatiotemporal import BoundingBox, RawDetection


def _import_cv2():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "Paket 'opencv-python-headless' belum terpasang. "
            "Jalankan `pip install -r requirements.txt` di folder analyzer."
        ) from exc
    return cv2


@dataclass(frozen=True)
class ColorAnalysisResult:
    stage: str
    stage_class_id: int
    maturity_index: float
    l_star_avg: float
    a_star_avg: float
    b_star_avg: float
    dark_pixel_ratio: float
    is_anomaly: bool
    foreground_pixels: int
    raw_maturity_index: float | None = None
    pot_id: str | None = None
    variety: str | None = None


@dataclass(frozen=True)
class GrabCutSegmentDetail:
    crop_bgr: np.ndarray
    fg_mask: np.ndarray
    crop_box_px: tuple[int, int, int, int]  # (cx1, cy1, cx2, cy2) di frame asli
    inner_rect_px: tuple[int, int, int, int]  # (rx, ry, rw, rh) relatif terhadap crop


STAGE_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "Mentah": (70, 210, 90),
    "Setengah Matang": (20, 180, 255),
    "Matang": (50, 60, 240),
    "Anomali": (210, 70, 210),
}


def apply_polygon_roi(
    image_bgr: np.ndarray,
    roi_polygon: list[tuple[float, float]],
) -> np.ndarray:
    """Menutup area di luar poligon ROI (koordinat ternormalisasi 0..1) menjadi hitam."""
    if len(roi_polygon) < 3:
        return image_bgr

    cv2 = _import_cv2()
    h, w = image_bgr.shape[:2]
    pts = np.array(
        [[int(round(px * w)), int(round(py * h))] for px, py in roi_polygon],
        dtype=np.int32,
    )
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(mask, [pts], 255)
    return cv2.bitwise_and(image_bgr, image_bgr, mask=mask)


def auto_white_balance(image_bgr: np.ndarray) -> np.ndarray:
    """Gray-World Auto White Balance untuk meredam pergeseran suhu warna pagi/siang/sore."""
    if image_bgr.size == 0:
        return image_bgr

    img_f = image_bgr.astype(np.float32)
    channel_means = img_f.mean(axis=(0, 1))
    gray_mean = float(channel_means.mean())
    if gray_mean <= 1e-6:
        return image_bgr

    scales = np.where(channel_means > 1e-6, gray_mean / channel_means, 1.0)
    scales = np.clip(scales, 0.5, 2.0)
    balanced = np.clip(img_f * scales[np.newaxis, np.newaxis, :], 0.0, 255.0)
    return balanced.astype(np.uint8)


def segment_chili_grabcut_adaptive(
    image_bgr: np.ndarray,
    bbox: BoundingBox,
    margin_ratio: float = 0.30,
    iter_count: int = 5,
    morph_kernel_size: int = 3,
) -> GrabCutSegmentDetail:
    """GrabCut berbasis masker adaptif warna CIE L*a*b* (GC_INIT_WITH_MASK) + morfologi
    + filter komponen utama agar cabai miring/diagonal/lebar tersegmentasi utuh."""
    cv2 = _import_cv2()
    img_h, img_w = image_bgr.shape[:2]

    bx1 = max(0, min(img_w - 1, int(round(bbox.x1 * img_w))))
    by1 = max(0, min(img_h - 1, int(round(bbox.y1 * img_h))))
    bx2 = max(bx1 + 1, min(img_w, int(round(bbox.x2 * img_w))))
    by2 = max(by1 + 1, min(img_h, int(round(bbox.y2 * img_h))))

    bw = max(1, bx2 - bx1)
    bh = max(1, by2 - by1)
    eff_margin = max(0.30, float(margin_ratio))
    pad_x = max(8, int(round(bw * eff_margin)))
    pad_y = max(8, int(round(bh * eff_margin)))

    cx1 = max(0, bx1 - pad_x)
    cy1 = max(0, by1 - pad_y)
    cx2 = min(img_w, bx2 + pad_x)
    cy2 = min(img_h, by2 + pad_y)

    crop = image_bgr[cy1:cy2, cx1:cx2]
    crop_h, crop_w = crop.shape[:2]

    rect_x = max(1, bx1 - cx1)
    rect_y = max(1, by1 - cy1)
    rect_w = max(1, min(crop_w - rect_x - 1, bw))
    rect_h = max(1, min(crop_h - rect_y - 1, bh))

    if crop_h < 6 or crop_w < 6 or rect_w < 2 or rect_h < 2:
        fallback_mask = np.ones((crop_h, crop_w), dtype=np.uint8)
        return GrabCutSegmentDetail(
            crop_bgr=crop,
            fg_mask=fallback_mask,
            crop_box_px=(cx1, cy1, cx2, cy2),
            inner_rect_px=(rect_x, rect_y, rect_w, rect_h),
        )

    mx = rect_x + rect_w // 2
    my = rect_y + rect_h // 2

    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    l_ch = lab[:, :, 0] * (100.0 / 255.0)
    a_ch = lab[:, :, 1] - 128.0
    b_ch = lab[:, :, 2] - 128.0

    in_box = np.zeros((crop_h, crop_w), dtype=bool)
    in_box[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = True
    out_box = ~in_box
    if int(out_box.sum()) >= 5:
        bg_l = float(np.median(l_ch[out_box]))
        bg_a = float(np.median(a_ch[out_box]))
        bg_b = float(np.median(b_ch[out_box]))
    else:
        bg_l = float(np.median(l_ch))
        bg_a = float(np.median(a_ch))
        bg_b = float(np.median(b_ch))

    d_bg = np.sqrt(
        ((l_ch - bg_l) * 0.65) ** 2 + ((a_ch - bg_a) * 1.3) ** 2 + (b_ch - bg_b) ** 2
    )

    srx = max(2, int(round(rect_w * 0.26)))
    sry = max(2, int(round(rect_h * 0.26)))
    c_y1, c_y2 = max(rect_y, my - sry), min(rect_y + rect_h, my + sry + 1)
    c_x1, c_x2 = max(rect_x, mx - srx), min(rect_x + rect_w, mx + srx + 1)
    core_l = l_ch[c_y1:c_y2, c_x1:c_x2]
    core_a = a_ch[c_y1:c_y2, c_x1:c_x2]
    core_b = b_ch[c_y1:c_y2, c_x1:c_x2]
    core_chroma = np.sqrt(core_a * core_a + core_b * core_b)
    core_dbg = d_bg[c_y1:c_y2, c_x1:c_x2]
    not_glare = core_l < 85.0
    if int(not_glare.sum()) >= 5:
        dbg_thr = max(6.0, float(np.percentile(core_dbg[not_glare], 60)))
        valid_core = not_glare & (core_dbg >= dbg_thr)
    else:
        valid_core = np.zeros_like(core_l, dtype=bool)
    if int(valid_core.sum()) < 5:
        valid_core = (core_l < 85.0) & (core_chroma > 5.0)
    if int(valid_core.sum()) < 5:
        valid_core = np.ones_like(core_l, dtype=bool)
    med_l = float(np.median(core_l[valid_core]))
    med_a = float(np.median(core_a[valid_core]))
    med_b = float(np.median(core_b[valid_core]))

    # Jarak warna CIE L*a*b* berbobot: L*0.60 memisahkan beton/daun terang, a*1.4 memisahkan kayu cokelat/tembok pink
    d_core = np.sqrt(
        ((l_ch - med_l) * 0.60) ** 2 + ((a_ch - med_a) * 1.4) ** 2 + (b_ch - med_b) ** 2
    )

    # Default isi bbox = GC_PR_BGD (anti-bocor ke kayu/beton/tembok), hanya piksel sewarna cabai -> GC_PR_FGD
    gc_mask = np.full((crop_h, crop_w), cv2.GC_BGD, dtype=np.uint8)
    gc_mask[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = cv2.GC_PR_BGD
    gc_mask[in_box & (d_core < 13.0)] = cv2.GC_PR_FGD

    # Tolak warna berlawanan sumbu a*: cabai hijau (med_a <= -2) menolak kayu/tembok (a* > 0);
    # cabai merah (med_a >= 8) menolak daun hijau (a* < -2)
    if med_a <= -2.0:
        gc_mask[in_box & (a_ch > 0.0)] = cv2.GC_BGD
    elif med_a >= 8.0:
        gc_mask[in_box & (a_ch < -2.0)] = cv2.GC_BGD

    kernel = cv2.getStructuringElement(
        cv2.MORPH_ELLIPSE, (max(3, morph_kernel_size), max(3, morph_kernel_size))
    )

    core_d = d_core[c_y1:c_y2, c_x1:c_x2] - 0.15 * core_dbg
    best_flat = int(np.argmin(core_d))
    best_dy, best_dx = divmod(best_flat, max(1, core_d.shape[1]))
    anchor_y = c_y1 + best_dy
    anchor_x = c_x1 + best_dx

    chili_like = (in_box & (d_core < 9.5)).astype(np.uint8)
    cv2.ellipse(
        chili_like,
        (anchor_x, anchor_y),
        (max(1, int(round(rect_w * 0.06))), max(1, int(round(rect_h * 0.08)))),
        0,
        0,
        360,
        1,
        -1,
    )
    _, cc_lbl, _, _ = cv2.connectedComponentsWithStats(chili_like, connectivity=8)
    c_lbl = int(cc_lbl[anchor_y, anchor_x])
    inner_area = max(1, rect_w * rect_h)
    if c_lbl > 0:
        fg_seed = cc_lbl == c_lbl
        if int(fg_seed.sum()) > 40:
            fg_seed = cv2.erode(fg_seed.astype(np.uint8), kernel, iterations=1) > 0
        if int(fg_seed.sum()) > inner_area * 0.28:
            thr = float(np.percentile(d_core[fg_seed], 50))
            fg_seed = fg_seed & (d_core <= thr)
            if int(fg_seed.sum()) > 30:
                fg_seed = cv2.erode(fg_seed.astype(np.uint8), kernel, iterations=1) > 0
        inner_safe = np.zeros((crop_h, crop_w), dtype=bool)
        if rect_w > 4 and rect_h > 4:
            inner_safe[rect_y + 2 : rect_y + rect_h - 2, rect_x + 2 : rect_x + rect_w - 2] = True
        else:
            inner_safe = in_box
        gc_mask[fg_seed & inner_safe] = cv2.GC_FGD

    if int(np.sum(gc_mask == cv2.GC_FGD)) < 3:
        cv2.ellipse(
            gc_mask,
            (anchor_x, anchor_y),
            (max(1, int(round(rect_w * 0.06))), max(1, int(round(rect_h * 0.08)))),
            0,
            0,
            360,
            int(cv2.GC_FGD),
            -1,
        )

    bgd_model = np.zeros((1, 65), dtype=np.float64)
    fgd_model = np.zeros((1, 65), dtype=np.float64)

    try:
        cv2.grabCut(
            crop,
            gc_mask,
            None,
            bgd_model,
            fgd_model,
            max(1, iter_count),
            cv2.GC_INIT_WITH_MASK,
        )
        fg_mask = np.where(
            (gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD),
            1,
            0,
        ).astype(np.uint8)
    except cv2.error:
        fg_mask = np.zeros((crop_h, crop_w), dtype=np.uint8)
        fg_mask[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = 1

    if morph_kernel_size >= 3:
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel)

    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg_mask, connectivity=8)
    if num_labels > 2:
        a_lbl = int(labels[anchor_y, anchor_x])
        if a_lbl > 0:
            fg_mask = (labels == a_lbl).astype(np.uint8)
        else:
            largest_lbl = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            fg_mask = (labels == largest_lbl).astype(np.uint8)

    if int(fg_mask.sum()) < 20 or int(fg_mask.sum()) / inner_area < 0.03:
        fg_mask = np.zeros((crop_h, crop_w), dtype=np.uint8)
        ax_x = max(1, int(round(rect_w * 0.35)))
        ax_y = max(1, int(round(rect_h * 0.38)))
        cv2.ellipse(fg_mask, (mx, my), (ax_x, ax_y), 0, 0, 360, 1, -1)
        if int(fg_mask.sum()) == 0:
            fg_mask[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = 1

    return GrabCutSegmentDetail(
        crop_bgr=crop,
        fg_mask=fg_mask,
        crop_box_px=(cx1, cy1, cx2, cy2),
        inner_rect_px=(rect_x, rect_y, rect_w, rect_h),
    )


def segment_chili_grabcut_detailed(
    image_bgr: np.ndarray,
    bbox: BoundingBox,
    margin_ratio: float = 0.15,
    iter_count: int = 5,
    morph_kernel_size: int = 3,
) -> GrabCutSegmentDetail:
    """Memotong citra di sekitar bounding box (+margin), lalu menjalankan GrabCut + morfologi."""
    cv2 = _import_cv2()
    img_h, img_w = image_bgr.shape[:2]

    bx1 = max(0, min(img_w - 1, int(round(bbox.x1 * img_w))))
    by1 = max(0, min(img_h - 1, int(round(bbox.y1 * img_h))))
    bx2 = max(bx1 + 1, min(img_w, int(round(bbox.x2 * img_w))))
    by2 = max(by1 + 1, min(img_h, int(round(bbox.y2 * img_h))))

    bw = max(1, bx2 - bx1)
    bh = max(1, by2 - by1)
    pad_x = max(2, int(round(bw * margin_ratio)))
    pad_y = max(2, int(round(bh * margin_ratio)))

    cx1 = max(0, bx1 - pad_x)
    cy1 = max(0, by1 - pad_y)
    cx2 = min(img_w, bx2 + pad_x)
    cy2 = min(img_h, by2 + pad_y)

    crop = image_bgr[cy1:cy2, cx1:cx2]
    crop_h, crop_w = crop.shape[:2]

    rect_x = max(1, bx1 - cx1)
    rect_y = max(1, by1 - cy1)
    rect_w = max(1, min(crop_w - rect_x - 1, bw))
    rect_h = max(1, min(crop_h - rect_y - 1, bh))

    if crop_h < 6 or crop_w < 6 or rect_w < 2 or rect_h < 2:
        fallback_mask = np.ones((crop_h, crop_w), dtype=np.uint8)
        return GrabCutSegmentDetail(
            crop_bgr=crop,
            fg_mask=fallback_mask,
            crop_box_px=(cx1, cy1, cx2, cy2),
            inner_rect_px=(rect_x, rect_y, rect_w, rect_h),
        )

    gc_mask = np.zeros((crop_h, crop_w), dtype=np.uint8)
    bgd_model = np.zeros((1, 65), dtype=np.float64)
    fgd_model = np.zeros((1, 65), dtype=np.float64)

    try:
        cv2.grabCut(
            crop,
            gc_mask,
            (rect_x, rect_y, rect_w, rect_h),
            bgd_model,
            fgd_model,
            max(1, iter_count),
            cv2.GC_INIT_WITH_RECT,
        )
        fg_mask = np.where(
            (gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD),
            1,
            0,
        ).astype(np.uint8)
    except cv2.error:
        fg_mask = np.zeros((crop_h, crop_w), dtype=np.uint8)
        fg_mask[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = 1

    if morph_kernel_size >= 3:
        kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (morph_kernel_size, morph_kernel_size)
        )
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel)

    inner_area = max(1, rect_w * rect_h)
    if int(fg_mask.sum()) / inner_area < 0.15:
        aspect = rect_w / max(1.0, float(rect_h))
        if aspect >= 0.42:
            # Pada kotak lebar/diagonal (aspect >= 0.42), elips tegak akan membulat besar dan
            # meluber keluar kulit buah (terkena tembok/daun). Gunakan GrabCut adaptif warna LAB.
            return segment_chili_grabcut_adaptive(
                image_bgr=image_bgr,
                bbox=bbox,
                margin_ratio=max(0.30, margin_ratio),
                iter_count=iter_count,
                morph_kernel_size=morph_kernel_size,
            )
        fg_mask = np.zeros((crop_h, crop_w), dtype=np.uint8)
        cx_in = rect_x + rect_w // 2
        cy_in = rect_y + rect_h // 2
        ax_x = max(1, int(round(rect_w * 0.35)))
        ax_y = max(1, int(round(rect_h * 0.38)))
        cv2.ellipse(fg_mask, (cx_in, cy_in), (ax_x, ax_y), 0, 0, 360, 1, -1)
        if int(fg_mask.sum()) == 0:
            fg_mask[rect_y : rect_y + rect_h, rect_x : rect_x + rect_w] = 1

    return GrabCutSegmentDetail(
        crop_bgr=crop,
        fg_mask=fg_mask,
        crop_box_px=(cx1, cy1, cx2, cy2),
        inner_rect_px=(rect_x, rect_y, rect_w, rect_h),
    )


def segment_chili_grabcut(
    image_bgr: np.ndarray,
    bbox: BoundingBox,
    margin_ratio: float = 0.15,
    iter_count: int = 5,
    morph_kernel_size: int = 3,
) -> tuple[np.ndarray, np.ndarray]:
    """Wrapper ringkas mengembalikan (crop_bgr, binary_mask_uint8)."""
    detail = segment_chili_grabcut_detailed(
        image_bgr,
        bbox,
        margin_ratio=margin_ratio,
        iter_count=iter_count,
        morph_kernel_size=morph_kernel_size,
    )
    return detail.crop_bgr, detail.fg_mask


def classify_maturity_stage(
    maturity_index: float,
    is_anomaly: bool,
    unripe_threshold_index: float = 0.0,
    harvest_target_index: float = 40.0,
) -> tuple[int, str]:
    """Memetakan Indeks Kematangan Kromatik Im (skala standar 40, Mao dkk., 2025) ke fase cabai:
    - Mentah (Hijau): Im < 0.0
    - Setengah Matang (Breaker / Turning): 0.0 <= Im < 40.0
    - Matang (Merah Siap Panen): Im >= 40.0
    """
    if is_anomaly:
        return 3, "Anomali"
    if maturity_index < unripe_threshold_index:
        return 0, "Mentah"
    if maturity_index < harvest_target_index:
        return 1, "Setengah Matang"
    return 2, "Matang"


def compute_color_index(l_star_avg: float, a_star_avg: float, b_star_avg: float) -> float:
    """Persamaan (2.3) Proposal TA (Mao dkk., 2025): Im = (1000 * a*_avg) / (L*_avg * b*_avg).

    Penyebut dijaga tetap positif (L*_eff >= 10, b*_eff >= 5) dan Im dibatasi [-100, 100]
    agar buah hijau tua di area bayangan (b* mendekati 0 atau sedikit negatif)
    tidak mengalami pembalikan tanda (false Matang) maupun lonjakan ekstrem.
    """
    l_eff = max(float(l_star_avg), 10.0)
    b_eff = max(float(b_star_avg), 5.0)
    raw_im = (1000.0 * float(a_star_avg)) / (l_eff * b_eff)
    return round(max(-100.0, min(100.0, raw_im)), 2)


def normalize_variety_maturity_index(
    raw_maturity_index: float,
    ripe_ref_index: float,
    harvest_target_index: float = 40.0,
) -> float:
    """Menormalisasi Im mentah suatu varietas ke skala standar harvest_target_index (default 40):
    Im_norm = (Im_raw / ripe_ref_index) * harvest_target_index.
    Contoh Bara (ripe_ref_index=33): Im_raw=33 -> (33/33)*40 = 40.0 (Matang).
    Contoh Pelita (ripe_ref_index=40): Im_raw=35 -> (35/40)*40 = 35.0 (Setengah Matang).
    """
    if ripe_ref_index <= 1e-6 or abs(ripe_ref_index - harvest_target_index) < 1e-6:
        return round(raw_maturity_index, 2)
    scaled = (raw_maturity_index / ripe_ref_index) * harvest_target_index
    return round(max(-120.0, min(120.0, scaled)), 2)


def _evaluate_masked_lab(
    crop_bgr: np.ndarray,
    fg_mask: np.ndarray,
    config: AnalyzerConfig,
    bbox: BoundingBox | None = None,
) -> ColorAnalysisResult:
    cv2 = _import_cv2()
    lab = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    fg_pixels = lab[fg_mask == 1]
    pixel_count = int(fg_pixels.shape[0])

    pot_zone = config.resolve_pot_zone(bbox.centroid()[0]) if bbox is not None else None
    pot_id = pot_zone.id if pot_zone is not None else None
    variety = pot_zone.variety if pot_zone is not None else None

    if pixel_count == 0:
        return ColorAnalysisResult(
            stage="Mentah",
            stage_class_id=0,
            maturity_index=0.0,
            raw_maturity_index=0.0,
            l_star_avg=0.0,
            a_star_avg=0.0,
            b_star_avg=0.0,
            dark_pixel_ratio=0.0,
            is_anomaly=False,
            foreground_pixels=0,
            pot_id=pot_id,
            variety=variety,
        )

    # Konversi skala OpenCV 8-bit LAB ke skala standar CIE L*a*b* (Persamaan 2.2)
    l_star = fg_pixels[:, 0] * (100.0 / 255.0)
    a_star = fg_pixels[:, 1] - 128.0
    b_star = fg_pixels[:, 2] - 128.0

    l_star_avg = float(l_star.mean())
    a_star_avg = float(a_star.mean())
    b_star_avg = float(b_star.mean())

    # Cek anomali (busuk/nekrosis): piksel harus gelap (L* < ambang) SEKALIGUS kusam/tidak berwarna
    # (Chroma C* < ambang), sehingga cabai hijau tua / merah tua sehat tidak salah dikira Anomali.
    chroma = np.sqrt(a_star * a_star + b_star * b_star)
    dark_mask = (l_star < config.anomaly_l_threshold) & (
        chroma < config.anomaly_chroma_threshold
    )
    dark_ratio = float(np.mean(dark_mask))
    is_anomaly = dark_ratio >= config.anomaly_dark_ratio_threshold

    # Persamaan (2.3): Color Index CIE L*a*b* (Mao dkk., 2025) lalu normalisasi per varietas pot ke skala 40
    raw_maturity_index = compute_color_index(l_star_avg, a_star_avg, b_star_avg)
    ripe_ref = pot_zone.ripe_ref_index if pot_zone is not None else config.harvest_target_index
    unripe_thr = (
        pot_zone.unripe_threshold_index
        if pot_zone is not None
        else config.unripe_threshold_index
    )
    maturity_index = normalize_variety_maturity_index(
        raw_maturity_index,
        ripe_ref_index=ripe_ref,
        harvest_target_index=config.harvest_target_index,
    )

    stage_class_id, stage = classify_maturity_stage(
        maturity_index=maturity_index,
        is_anomaly=is_anomaly,
        unripe_threshold_index=unripe_thr,
        harvest_target_index=config.harvest_target_index,
    )

    return ColorAnalysisResult(
        stage=stage,
        stage_class_id=stage_class_id,
        maturity_index=maturity_index,
        raw_maturity_index=raw_maturity_index,
        l_star_avg=round(l_star_avg, 3),
        a_star_avg=round(a_star_avg, 3),
        b_star_avg=round(b_star_avg, 3),
        dark_pixel_ratio=round(dark_ratio, 3),
        is_anomaly=is_anomaly,
        foreground_pixels=pixel_count,
        pot_id=pot_id,
        variety=variety,
    )


def analyze_chili_color(
    balanced_bgr: np.ndarray,
    bbox: BoundingBox,
    config: AnalyzerConfig,
) -> ColorAnalysisResult:
    """Menjalankan GrabCut + Morfologi -> Cek Anomali (L* & C*) -> CIE L*a*b* Color Index (Im) per pot."""
    detail = segment_chili_grabcut_detailed(
        balanced_bgr,
        bbox,
        margin_ratio=config.grabcut_margin_ratio,
        iter_count=config.grabcut_iterations,
        morph_kernel_size=config.morph_kernel_size,
    )
    return _evaluate_masked_lab(detail.crop_bgr, detail.fg_mask, config, bbox=bbox)


def render_grabcut_debug_panel(
    detail: GrabCutSegmentDetail,
    color_res: ColorAnalysisResult,
    output_path: Path,
    panel_size: int = 240,
) -> Path:
    """Menyimpan panel perbandingan 3 kolom: Crop (+BBox) | Masker GrabCut | Kulit Cabai Murni."""
    cv2 = _import_cv2()

    crop_with_box = detail.crop_bgr.copy()
    rx, ry, rw, rh = detail.inner_rect_px
    cv2.rectangle(crop_with_box, (rx, ry), (rx + rw, ry + rh), (0, 230, 80), 2)

    mask_vis = cv2.cvtColor((detail.fg_mask * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    fg_only = cv2.bitwise_and(detail.crop_bgr, detail.crop_bgr, mask=detail.fg_mask)

    def _fit_square(img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        scale = min(panel_size / max(w, 1), panel_size / max(h, 1))
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_NEAREST)
        canvas = np.full((panel_size, panel_size, 3), 24, dtype=np.uint8)
        ox = (panel_size - nw) // 2
        oy = (panel_size - nh) // 2
        canvas[oy : oy + nh, ox : ox + nw] = resized
        return canvas

    p1 = _fit_square(crop_with_box)
    p2 = _fit_square(mask_vis)
    p3 = _fit_square(fg_only)

    header_h = 34
    footer_h = 44
    gap = 8
    total_w = panel_size * 3 + gap * 4
    total_h = header_h + panel_size + footer_h + gap * 2

    board = np.full((total_h, total_w, 3), 18, dtype=np.uint8)
    titles = ["1. Crop + White Balance", "2. Masker GrabCut", "3. Kulit Cabai Murni"]
    for idx, (panel, title) in enumerate(zip((p1, p2, p3), titles, strict=True)):
        x0 = gap + idx * (panel_size + gap)
        board[header_h : header_h + panel_size, x0 : x0 + panel_size] = panel
        cv2.putText(
            board,
            title,
            (x0 + 4, 23),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            (235, 235, 235),
            1,
            cv2.LINE_AA,
        )

    stage_color = STAGE_COLORS_BGR.get(color_res.stage, (255, 255, 255))
    footer_y = header_h + panel_size + 30
    summary_text = (
        f"Fase: {color_res.stage} | Im: {color_res.maturity_index:.2f} | "
        f"L*:{color_res.l_star_avg:.1f} a*:{color_res.a_star_avg:.1f} b*:{color_res.b_star_avg:.1f} | "
        f"Px: {color_res.foreground_pixels}"
    )
    cv2.putText(
        board,
        summary_text,
        (gap + 4, footer_y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        stage_color,
        1,
        cv2.LINE_AA,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), board, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return output_path


def render_grabcut_overlay(
    image_path: Path,
    detections: list[RawDetection],
    config: AnalyzerConfig,
    output_path: Path,
    debug_dir: Path | None = None,
    precomputed_details: dict[int, GrabCutSegmentDetail] | None = None,
    track_ids: list[str] | None = None,
    show_labels: bool = False,
) -> Path:
    """Merender foto full-frame dengan kontur hasil GrabCut (tanpa teks label menumpuk di atas kotak
    karena detail ID, fase, dan Im sudah ditampilkan interaktif saat hover di web)."""
    cv2 = _import_cv2()
    image_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image_bgr is None:
        raise RuntimeError(f"Gagal membaca citra {image_path} untuk visualisasi GrabCut.")

    balanced_bgr = auto_white_balance(image_bgr)
    overlay = image_bgr.copy()
    img_h, img_w = overlay.shape[:2]

    # Gambar batas ROI jika dikonfigurasi
    if len(config.roi_polygon) >= 3:
        pts = np.array(
            [[int(round(px * img_w)), int(round(py * img_h))] for px, py in config.roi_polygon],
            dtype=np.int32,
        )
        cv2.polylines(overlay, [pts], isClosed=True, color=(255, 220, 40), thickness=2)

    for idx, det in enumerate(detections, start=1):
        detail = (
            precomputed_details.get(id(det))
            if precomputed_details is not None
            else None
        )
        if detail is None:
            detail = segment_chili_grabcut_detailed(
                balanced_bgr,
                det.bbox,
                margin_ratio=config.grabcut_margin_ratio,
                iter_count=config.grabcut_iterations,
                morph_kernel_size=config.morph_kernel_size,
            )
        use_det_state = det.class_name in STAGE_COLORS_BGR
        if use_det_state and debug_dir is None:
            color_res = None
            eff_stage = det.class_name
            eff_anomaly = det.is_anomaly
            eff_im = det.maturity_index
        else:
            color_res = _evaluate_masked_lab(detail.crop_bgr, detail.fg_mask, config, bbox=det.bbox)
            eff_stage = det.class_name if use_det_state else color_res.stage
            eff_anomaly = det.is_anomaly if use_det_state else color_res.is_anomaly
            eff_im = det.maturity_index if use_det_state else color_res.maturity_index
        stage_color = STAGE_COLORS_BGR.get(eff_stage, (0, 255, 0))

        cx1, cy1, cx2, cy2 = detail.crop_box_px
        roi_slice = overlay[cy1:cy2, cx1:cx2]
        mask_bool = detail.fg_mask == 1

        # Highlight semi-transparan di dalam area kulit cabai hasil GrabCut
        tint = np.zeros_like(roi_slice)
        tint[:] = stage_color
        blended = cv2.addWeighted(roi_slice, 0.72, tint, 0.28, 0)
        roi_slice[mask_bool] = blended[mask_bool]

        # Garis kontur tegas hasil GrabCut
        contours, _ = cv2.findContours(
            detail.fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        cv2.drawContours(roi_slice, contours, -1, stage_color, 2)

        if show_labels:
            # Label opsional di atas kotak buah (nonaktif secara default karena web sudah menyediakan hover interaktif)
            bx1 = max(0, min(img_w - 1, int(round(det.bbox.x1 * img_w))))
            by1 = max(0, min(img_h - 1, int(round(det.bbox.y1 * img_h))))
            tid = track_ids[idx - 1] if (track_ids is not None and idx - 1 < len(track_ids)) else None
            if tid:
                short_num = tid.replace("CHILI-", "").lstrip("0") or "0"
                tag = f"#{short_num}[M]" if det.source == "manual" else f"#{short_num}"
            else:
                tag = f"#{idx}[M]" if det.source == "manual" else f"#{idx}"
            label = (
                f"{tag} Anomali"
                if eff_anomaly
                else f"{tag} {eff_stage} (Im={eff_im:.1f})"
            )
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.52, 1)
            ly1 = max(0, by1 - th - 8)
            cv2.rectangle(overlay, (bx1, ly1), (min(img_w - 1, bx1 + tw + 8), ly1 + th + 8), (18, 18, 18), -1)
            cv2.putText(
                overlay,
                label,
                (bx1 + 4, ly1 + th + 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.52,
                stage_color,
                1,
                cv2.LINE_AA,
            )

        if debug_dir is not None:
            render_grabcut_debug_panel(
                detail=detail,
                color_res=color_res,
                output_path=debug_dir / f"chili_{idx:02d}_grabcut.jpg",
            )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), overlay, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return output_path


def enrich_detections_with_grabcut(
    image_path: Path,
    detections: list[RawDetection],
    config: AnalyzerConfig,
    debug_dir: Path | None = None,
    detail_cache: dict[int, GrabCutSegmentDetail] | None = None,
) -> list[RawDetection]:
    """Menjalankan Auto White Balance + GrabCut + Morfologi + CIE L*a*b* pada setiap bbox.
    Jika detail_cache diberikan, masker GrabCut tiap deteksi disimpan untuk dipakai ulang
    oleh render_grabcut_overlay (menghilangkan GrabCut ganda sehingga 2x lebih cepat)."""
    if not detections:
        return []

    cv2 = _import_cv2()
    image_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image_bgr is None:
        raise RuntimeError(f"Gagal membaca citra {image_path} untuk segmentasi GrabCut.")

    balanced_bgr = auto_white_balance(image_bgr)
    enriched: list[RawDetection] = []

    for idx, det in enumerate(detections, start=1):
        detail = segment_chili_grabcut_detailed(
            balanced_bgr,
            det.bbox,
            margin_ratio=config.grabcut_margin_ratio,
            iter_count=config.grabcut_iterations,
            morph_kernel_size=config.morph_kernel_size,
        )
        color = _evaluate_masked_lab(detail.crop_bgr, detail.fg_mask, config, bbox=det.bbox)
        if debug_dir is not None:
            render_grabcut_debug_panel(
                detail=detail,
                color_res=color,
                output_path=debug_dir / f"chili_{idx:02d}_grabcut.jpg",
            )
        new_det = RawDetection(
            class_id=color.stage_class_id,
            class_name=color.stage,
            maturity_index=color.maturity_index,
            raw_maturity_index=color.raw_maturity_index,
            confidence=det.confidence,
            bbox=det.bbox,
            is_anomaly=color.is_anomaly,
            l_star_avg=color.l_star_avg,
            a_star_avg=color.a_star_avg,
            b_star_avg=color.b_star_avg,
            pot_id=color.pot_id,
            variety=color.variety,
            source=det.source,
            manual_id=det.manual_id,
            pinned_track_id=det.pinned_track_id,
        )
        if detail_cache is not None:
            detail_cache[id(new_det)] = detail
        enriched.append(new_det)

    return enriched


def apply_detection_overrides(
    detections: list[RawDetection],
    overrides: list[dict],
    config: AnalyzerConfig,
    protected_manual_ids: set[str] | None = None,
) -> list[RawDetection]:
    """Menerapkan koreksi manual pengguna pada deteksi:
    - 'delete'       : menghapus kotak deteksi (false positive / warisan sesi lalu).
                       Tidak pernah menghapus kotak manual yang digambar langsung pada sesi ini
                       (protected_manual_ids) dan menggunakan IoU >= 0.50 agar tidak mengenai cabai tetangga.
    - 'not_anomaly'  : memaksa buah bukan Anomali dan mengklasifikasikan ulang dari nilai Im
    - 'mark_anomaly' : menandai buah sebagai Anomali secara manual
    """
    if not detections or not overrides:
        return detections

    protected = protected_manual_ids or set()
    parsed_overrides: list[tuple[BoundingBox, str]] = []
    for ov in overrides:
        if not isinstance(ov, dict):
            continue
        action = str(ov.get("action") or "").strip().lower()
        if action not in {"delete", "not_anomaly", "mark_anomaly"}:
            continue
        bbox_raw = ov.get("bbox")
        try:
            if isinstance(bbox_raw, dict):
                ov_box = BoundingBox(
                    x1=float(bbox_raw["x1"]),
                    y1=float(bbox_raw["y1"]),
                    x2=float(bbox_raw["x2"]),
                    y2=float(bbox_raw["y2"]),
                )
            else:
                ov_box = BoundingBox(
                    x1=float(ov["bbox_x1"]),
                    y1=float(ov["bbox_y1"]),
                    x2=float(ov["bbox_x2"]),
                    y2=float(ov["bbox_y2"]),
                )
            if ov_box.x2 <= ov_box.x1 or ov_box.y2 <= ov_box.y1:
                continue
            parsed_overrides.append((ov_box, action))
        except (KeyError, TypeError, ValueError):
            continue

    if not parsed_overrides:
        return detections

    result: list[RawDetection] = []
    for det in detections:
        matched_action: str | None = None
        best_iou = 0.0
        for ov_box, action in parsed_overrides:
            iou = det.bbox.iou(ov_box)
            if iou >= 0.50 and iou >= best_iou:
                best_iou = iou
                matched_action = action

        if matched_action == "delete":
            if det.source == "manual" and det.manual_id and det.manual_id in protected:
                result.append(det)
                continue
            continue

        if matched_action == "not_anomaly":
            pot_zone = config.resolve_pot_zone(det.bbox.centroid()[0])
            unripe_thr = (
                pot_zone.unripe_threshold_index
                if pot_zone is not None
                else config.unripe_threshold_index
            )
            stage_id, stage_name = classify_maturity_stage(
                maturity_index=det.maturity_index,
                is_anomaly=False,
                unripe_threshold_index=unripe_thr,
                harvest_target_index=config.harvest_target_index,
            )
            result.append(
                RawDetection(
                    class_id=stage_id,
                    class_name=stage_name,
                    maturity_index=det.maturity_index,
                    raw_maturity_index=det.raw_maturity_index,
                    confidence=det.confidence,
                    bbox=det.bbox,
                    is_anomaly=False,
                    l_star_avg=det.l_star_avg,
                    a_star_avg=det.a_star_avg,
                    b_star_avg=det.b_star_avg,
                    pot_id=det.pot_id,
                    variety=det.variety,
                    source=det.source,
                    manual_id=det.manual_id,
                    pinned_track_id=det.pinned_track_id,
                )
            )
            continue

        if matched_action == "mark_anomaly":
            result.append(
                RawDetection(
                    class_id=3,
                    class_name="Anomali",
                    maturity_index=det.maturity_index,
                    raw_maturity_index=det.raw_maturity_index,
                    confidence=det.confidence,
                    bbox=det.bbox,
                    is_anomaly=True,
                    l_star_avg=det.l_star_avg,
                    a_star_avg=det.a_star_avg,
                    b_star_avg=det.b_star_avg,
                    pot_id=det.pot_id,
                    variety=det.variety,
                    source=det.source,
                    manual_id=det.manual_id,
                    pinned_track_id=det.pinned_track_id,
                )
            )
            continue

        result.append(det)

    return result
