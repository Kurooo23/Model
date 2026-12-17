from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ClassSpec:
    id: int
    name: str
    maturity_index: float

    @classmethod
    def from_dict(cls, data: dict) -> ClassSpec:
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            maturity_index=float(data["maturityIndex"]),
        )


def _default_classes() -> list[ClassSpec]:
    # Sesuai Proposal TA (Tabel 3.6 & Subbab 3.3.2): 1 kelas deteksi tunggal 'cabai'
    return [
        ClassSpec(id=0, name="cabai", maturity_index=0.0),
    ]


def _parse_roi_polygon(raw: object) -> list[tuple[float, float]]:
    if not isinstance(raw, list):
        return []
    pts: list[tuple[float, float]] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            pts.append((float(item[0]), float(item[1])))
    return pts


@dataclass
class AnalyzerConfig:
    model_path: str = "models/rtdetr_chili.onnx"
    # Resolusi citra sampel (0 = resolusi asli kamera 4 MP 2560x1440)
    capture_width: int = 0
    capture_height: int = 0
    # Ukuran citra inferensi RT-DETR (Tabel 3.6)
    input_width: int = 640
    input_height: int = 640
    # Confidence threshold 0.3 - 0.5 & IoU evaluasi 0.50 (Tabel 3.6)
    confidence_threshold: float = 0.45
    eval_iou_threshold: float = 0.50
    iou_match_threshold: float = 0.25
    max_centroid_distance: float = 0.15
    threads: int = 0
    # Polygon ROI ternormalisasi [[x1, y1], [x2, y2], ...]; kosong = seluruh frame
    roi_polygon: list[tuple[float, float]] = field(default_factory=list)
    # Parameter GrabCut (K=5) + Morfologi + CIE L*a*b* Color Index (Mao dkk., 2025; Pers. 2.2-2.5)
    enable_grabcut_color: bool = True
    grabcut_margin_ratio: float = 0.15
    grabcut_iterations: int = 5
    morph_kernel_size: int = 3
    unripe_threshold_index: float = 0.0
    harvest_target_index: float = 40.0
    anomaly_l_threshold: float = 25.0
    anomaly_dark_ratio_threshold: float = 0.35
    classes: list[ClassSpec] = field(default_factory=_default_classes)

    @classmethod
    def load_or_default(cls, path: Path | None) -> AnalyzerConfig:
        if path is None or not path.exists():
            return cls()
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ValueError(f"Gagal membaca file konfigurasi {path}: {exc}") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Format JSON konfigurasi {path} tidak valid: {exc}") from exc

        classes_raw = data.get("classes")
        classes = (
            [ClassSpec.from_dict(item) for item in classes_raw]
            if isinstance(classes_raw, list)
            else _default_classes()
        )
        return cls(
            model_path=str(data.get("modelPath", "models/rtdetr_chili.onnx")),
            capture_width=int(data.get("captureWidth", 0)),
            capture_height=int(data.get("captureHeight", 0)),
            input_width=int(data.get("inputWidth", 640)),
            input_height=int(data.get("inputHeight", 640)),
            confidence_threshold=float(data.get("confidenceThreshold", 0.45)),
            eval_iou_threshold=float(data.get("evalIouThreshold", 0.50)),
            iou_match_threshold=float(data.get("iouMatchThreshold", 0.25)),
            max_centroid_distance=float(data.get("maxCentroidDistance", 0.15)),
            threads=int(data.get("threads", 0)),
            roi_polygon=_parse_roi_polygon(data.get("roiPolygon")),
            enable_grabcut_color=bool(data.get("enableGrabcutColor", True)),
            grabcut_margin_ratio=float(data.get("grabcutMarginRatio", 0.15)),
            grabcut_iterations=int(data.get("grabcutIterations", 5)),
            morph_kernel_size=int(data.get("morphKernelSize", 3)),
            unripe_threshold_index=float(data.get("unripeThresholdIndex", 0.0)),
            harvest_target_index=float(data.get("harvestTargetIndex", 40.0)),
            anomaly_l_threshold=float(data.get("anomalyLThreshold", 25.0)),
            anomaly_dark_ratio_threshold=float(
                data.get("anomalyDarkRatioThreshold", 0.35)
            ),
            classes=classes,
        )

    def effective_threads(self) -> int:
        if self.threads > 0:
            return self.threads
        return os.cpu_count() or 4

    def class_by_id(self, class_id: int) -> ClassSpec | None:
        for cls_spec in self.classes:
            if cls_spec.id == class_id:
                return cls_spec
        return None
