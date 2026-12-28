from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

import numpy as np
from PIL import Image

from chili_analyzer.color_analysis import apply_polygon_roi, enrich_detections_with_grabcut
from chili_analyzer.config import AnalyzerConfig
from chili_analyzer.spatiotemporal import BoundingBox, RawDetection


def _import_ort():
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeError(
            "Paket Python 'onnxruntime' belum terpasang. Jalankan `pip install -r requirements.txt` di folder analyzer."
        ) from exc
    return ort


def onnxruntime_available() -> bool:
    try:
        _import_ort()
        return True
    except RuntimeError:
        return False


def preprocess_image(
    path: Path,
    target_w: int,
    target_h: int,
    roi_polygon: list[tuple[float, float]] | None = None,
) -> np.ndarray:
    """Memuat gambar RGB, terapkan polygon ROI (jika diatur), resize ke (target_w x target_h), lalu NCHW float32 [0.0, 1.0]."""
    try:
        with Image.open(path) as img:
            rgb = img.convert("RGB")
            if roi_polygon and len(roi_polygon) >= 3:
                rgb_arr = np.asarray(rgb, dtype=np.uint8)
                bgr_masked = apply_polygon_roi(rgb_arr[:, :, ::-1].copy(), roi_polygon)
                rgb = Image.fromarray(bgr_masked[:, :, ::-1])
            resized = rgb.resize((target_w, target_h), Image.Resampling.BILINEAR)
            arr = np.asarray(resized, dtype=np.float32) / 255.0
    except OSError as exc:
        raise RuntimeError(f"Gagal membuka gambar {path}: {exc}") from exc

    # HWC -> NCHW [1, 3, H, W]
    chw = np.transpose(arr, (2, 0, 1))
    return np.ascontiguousarray(chw[np.newaxis, ...], dtype=np.float32)


def _best_class_score(scores: np.ndarray) -> tuple[int, float]:
    if np.any((scores < 0.0) | (scores > 1.0)):
        probs = 1.0 / (1.0 + np.exp(-np.clip(scores, -60.0, 60.0)))
    else:
        probs = scores
    best_idx = int(np.argmax(probs))
    return best_idx, float(probs[best_idx])


def _cxcywh_to_norm_xyxy(
    cx: float, cy: float, w: float, h: float, in_w: float, in_h: float
) -> BoundingBox:
    is_pixel_coords = cx > 1.5 or cy > 1.5 or w > 1.5 or h > 1.5
    if is_pixel_coords:
        ncx = cx / in_w
        ncy = cy / in_h
        nw = w / in_w
        nh = h / in_h
    else:
        ncx, ncy, nw, nh = cx, cy, w, h

    return BoundingBox(
        x1=min(1.0, max(0.0, ncx - nw * 0.5)),
        y1=min(1.0, max(0.0, ncy - nh * 0.5)),
        x2=min(1.0, max(0.0, ncx + nw * 0.5)),
        y2=min(1.0, max(0.0, ncy + nh * 0.5)),
    )


def _make_detection(
    class_id: int,
    confidence: float,
    bbox: BoundingBox,
    config: AnalyzerConfig,
) -> RawDetection:
    spec = config.class_by_id(class_id)
    if spec is not None:
        return RawDetection(
            class_id=class_id,
            class_name=spec.name,
            maturity_index=spec.maturity_index,
            confidence=confidence,
            bbox=bbox,
        )
    return RawDetection(
        class_id=class_id,
        class_name=f"Kelas-{class_id}",
        maturity_index=0.0,
        confidence=confidence,
        bbox=bbox,
    )


def _decode_split_tensors(
    logits: np.ndarray,
    boxes: np.ndarray,
    config: AnalyzerConfig,
) -> list[RawDetection]:
    in_w = float(config.input_width)
    in_h = float(config.input_height)
    dets: list[RawDetection] = []
    n = logits.shape[1]

    for i in range(n):
        best_cls, best_score = _best_class_score(logits[0, i])
        if best_score < config.confidence_threshold:
            continue
        cx, cy, w, h = (float(v) for v in boxes[0, i, :4])
        bbox = _cxcywh_to_norm_xyxy(cx, cy, w, h, in_w, in_h)
        dets.append(_make_detection(best_cls, best_score, bbox, config))
    return dets


def parse_rtdetr_outputs(
    outputs: list[np.ndarray], config: AnalyzerConfig
) -> list[RawDetection]:
    """Mendukung keluaran ONNX RT-DETR:
    - [1, N, 6] = [cx, cy, w, h, conf, class_id] (ekspor Ultralytics 8.4.x untuk 1 kelas)
    - [1, N, 4+C] = [cx, cy, w, h, class_scores...]
    - sepasang (pred_logits, pred_boxes)
    """
    if len(outputs) >= 2:
        t0 = np.asarray(outputs[0], dtype=np.float32)
        t1 = np.asarray(outputs[1], dtype=np.float32)
        if t0.ndim == 3 and t1.ndim == 3 and t0.shape[1] == t1.shape[1]:
            if t0.shape[2] == 4 and t1.shape[2] >= 1:
                return _decode_split_tensors(t1, t0, config)
            if t1.shape[2] == 4 and t0.shape[2] >= 1:
                return _decode_split_tensors(t0, t1, config)

    merged = np.asarray(outputs[0], dtype=np.float32)
    if merged.ndim != 3 or merged.shape[2] < 5:
        raise ValueError(
            f"Bentuk tensor output RT-DETR tidak dikenali: {merged.shape}. "
            "Diharapkan [1, N, 4 + kelas], [1, N, 6], atau sepasang pred_logits/pred_boxes."
        )

    in_w = float(config.input_width)
    in_h = float(config.input_height)
    is_ultralytics_xywh_conf_cls = merged.shape[2] == 6 and len(config.classes) == 1
    dets: list[RawDetection] = []

    for i in range(merged.shape[1]):
        row = merged[0, i]
        if is_ultralytics_xywh_conf_cls:
            best_score = float(row[4])
            best_cls = int(round(float(row[5])))
        else:
            best_cls, best_score = _best_class_score(row[4:])
        if best_score < config.confidence_threshold:
            continue
        bbox = _cxcywh_to_norm_xyxy(
            float(row[0]), float(row[1]), float(row[2]), float(row[3]), in_w, in_h
        )
        dets.append(_make_detection(best_cls, best_score, bbox, config))
    return dets


class RtDetrEngine:
    def __init__(self, model_path: Path, config: AnalyzerConfig) -> None:
        ort = _import_ort()
        self.config = config
        self.last_pure_inference_ms: float | None = None
        threads = config.effective_threads()

        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess_options.intra_op_num_threads = threads

        try:
            self.session = ort.InferenceSession(
                str(model_path),
                sess_options=sess_options,
                providers=["CPUExecutionProvider"],
            )
        except Exception as exc:
            raise RuntimeError(f"Gagal memuat model ONNX {model_path}: {exc}") from exc

        self.input_name = self.session.get_inputs()[0].name

    def predict(self, image_path: Path) -> list[RawDetection]:
        """Menjalankan inferensi RT-DETR + GrabCut/CIE L*a*b* pada satu citra."""
        return self.predict_batch([image_path])[0]

    def predict_batch(self, image_paths: list[Path]) -> list[list[RawDetection]]:
        if not image_paths:
            return []

        w = self.config.input_width
        h = self.config.input_height
        roi = self.config.roi_polygon
        workers = min(self.config.effective_threads(), len(image_paths))

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            inputs = list(pool.map(lambda p: preprocess_image(p, w, h, roi), image_paths))

        results: list[list[RawDetection]] = []
        for img_path, tensor in zip(image_paths, inputs, strict=True):
            try:
                t0 = time.perf_counter()
                outputs = self.session.run(None, {self.input_name: tensor})
                self.last_pure_inference_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            except Exception as exc:
                raise RuntimeError(f"Gagal menjalankan inferensi RT-DETR: {exc}") from exc
            raw_dets = parse_rtdetr_outputs(outputs, self.config)
            if self.config.enable_grabcut_color and raw_dets:
                raw_dets = enrich_detections_with_grabcut(img_path, raw_dets, self.config)
            results.append(raw_dets)
        return results
