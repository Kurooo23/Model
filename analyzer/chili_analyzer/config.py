from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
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


VARIETY_PROFILES: dict[str, dict[str, float]] = {
    # Umum / Standar: rumus asli Mao dkk. (2025) murni tanpa faktor koreksi varietas (Im_norm = Im_raw, matang >= 40)
    "umum": {"ripe_ref_index": 40.0, "unripe_threshold_index": 0.0},
    # Cabai Rawit Bara: hijau tua -> hijau kecokelatan/oranye -> merah-jingga mengkilap (Im_raw >= 33 -> skala 40)
    "bara": {"ripe_ref_index": 33.0, "unripe_threshold_index": 0.0},
    # Cabai Rawit Pelita F1: hijau gelap -> kemerahan/oranye -> merah menyala (skala standar 40)
    "pelita": {"ripe_ref_index": 40.0, "unripe_threshold_index": 0.0},
    # Cabai Rawit Juwita 25 F1 (tipe rawit putih): putih kekuningan (Im_norm < 4) -> oranye -> merah cerah (Im_raw >= 32 -> skala 40)
    "juwita": {"ripe_ref_index": 32.0, "unripe_threshold_index": 4.0},
}


@dataclass
class PotZone:
    id: str
    variety: str
    x_min: float
    x_max: float
    ripe_ref_index: float
    unripe_threshold_index: float = 0.0

    @classmethod
    def from_dict(cls, data: dict) -> PotZone:
        variety = str(data.get("variety", "umum")).strip().lower()
        preset = VARIETY_PROFILES.get(
            variety, {"ripe_ref_index": 40.0, "unripe_threshold_index": 0.0}
        )
        return cls(
            id=str(data["id"]),
            variety=variety,
            x_min=float(data.get("xMin", 0.0)),
            x_max=float(data.get("xMax", 1.0)),
            ripe_ref_index=float(data.get("ripeRefIndex", preset["ripe_ref_index"])),
            unripe_threshold_index=float(
                data.get("unripeThresholdIndex", preset["unripe_threshold_index"])
            ),
        )


def _default_pot_zones() -> list[PotZone]:
    # 3 pot berjajar (kiri -> tengah -> kanan sesuai foto lokasi tertandai):
    # Pot C (kiri, Umum/Standar) | Pot B (tengah, Bara) | Pot A (kanan, Pelita)
    return [
        PotZone(id="Pot C", variety="umum", x_min=0.0, x_max=0.40, ripe_ref_index=40.0, unripe_threshold_index=0.0),
        PotZone(id="Pot B", variety="bara", x_min=0.40, x_max=0.77, ripe_ref_index=33.0, unripe_threshold_index=0.0),
        PotZone(id="Pot A", variety="pelita", x_min=0.77, x_max=1.0, ripe_ref_index=40.0, unripe_threshold_index=0.0),
    ]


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
    model_path: str = "models/best.onnx"
    # Resolusi citra sampel (0 = resolusi asli kamera 4 MP 2560x1440)
    capture_width: int = 0
    capture_height: int = 0
    # Ukuran citra inferensi RT-DETR (Tabel 3.6)
    input_width: int = 640
    input_height: int = 640
    # Confidence threshold 0.3 - 0.5 & IoU evaluasi 0.50 (Tabel 3.6)
    confidence_threshold: float = 0.50
    eval_iou_threshold: float = 0.50
    iou_match_threshold: float = 0.25
    max_centroid_distance: float = 0.045
    threads: int = 0
    # Polygon ROI ternormalisasi [[x1, y1], [x2, y2], ...]; kosong = seluruh frame
    roi_polygon: list[tuple[float, float]] = field(default_factory=list)
    # Parameter GrabCut (K=5) + Morfologi + CIE L*a*b* Color Index (Mao dkk., 2025; Pers. 2.2-2.5)
    # Ambang target global tetap 40.0 sesuai Proposal TA.
    # Masing-masing pot pada pot_zones menormalisasi Im_raw ke skala standar 40:
    #   Im_norm = (Im_raw / pot.ripe_ref_index) * harvest_target_index
    # Contoh: Pot Bara (ripe_ref_index=33) -> Im_raw=33 menjadi (33/33)*40 = 40 (Matang);
    #         Pot Pelita (ripe_ref_index=40) -> Im_raw=40 menjadi (40/40)*40 = 40 (Matang).
    enable_grabcut_color: bool = True
    grabcut_margin_ratio: float = 0.15
    grabcut_iterations: int = 5
    morph_kernel_size: int = 3
    unripe_threshold_index: float = 0.0
    harvest_target_index: float = 40.0
    anomaly_l_threshold: float = 12.0
    anomaly_chroma_threshold: float = 6.0
    anomaly_dark_ratio_threshold: float = 0.45
    pot_zones: list[PotZone] = field(default_factory=_default_pot_zones)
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
        pot_zones_raw = data.get("potZones")
        pot_zones = (
            [PotZone.from_dict(item) for item in pot_zones_raw]
            if isinstance(pot_zones_raw, list)
            else _default_pot_zones()
        )
        return cls(
            model_path=str(data.get("modelPath", "models/best.onnx")),
            capture_width=int(data.get("captureWidth", 0)),
            capture_height=int(data.get("captureHeight", 0)),
            input_width=int(data.get("inputWidth", 640)),
            input_height=int(data.get("inputHeight", 640)),
            confidence_threshold=float(data.get("confidenceThreshold", 0.50)),
            eval_iou_threshold=float(data.get("evalIouThreshold", 0.50)),
            iou_match_threshold=float(data.get("iouMatchThreshold", 0.25)),
            max_centroid_distance=float(data.get("maxCentroidDistance", 0.045)),
            threads=int(data.get("threads", 0)),
            roi_polygon=_parse_roi_polygon(data.get("roiPolygon")),
            enable_grabcut_color=bool(data.get("enableGrabcutColor", True)),
            grabcut_margin_ratio=float(data.get("grabcutMarginRatio", 0.15)),
            grabcut_iterations=int(data.get("grabcutIterations", 5)),
            morph_kernel_size=int(data.get("morphKernelSize", 3)),
            unripe_threshold_index=float(data.get("unripeThresholdIndex", 0.0)),
            harvest_target_index=float(data.get("harvestTargetIndex", 40.0)),
            anomaly_l_threshold=float(data.get("anomalyLThreshold", 12.0)),
            anomaly_chroma_threshold=float(data.get("anomalyChromaThreshold", 6.0)),
            anomaly_dark_ratio_threshold=float(
                data.get("anomalyDarkRatioThreshold", 0.45)
            ),
            pot_zones=pot_zones,
            classes=classes,
        )

    def resolve_pot_zone(self, cx: float) -> PotZone | None:
        """Menentukan zona pot berdasarkan koordinat centroid X ternormalisasi (0..1)."""
        for idx, zone in enumerate(self.pot_zones):
            is_last = idx == len(self.pot_zones) - 1
            if zone.x_min <= cx < zone.x_max or (is_last and zone.x_min <= cx <= zone.x_max):
                return zone
        return None

    def with_pot_zones(self, zones: list[PotZone]) -> AnalyzerConfig:
        """Mengembalikan salinan config dengan pot_zones khusus untuk satu sesi."""
        return replace(self, pot_zones=list(zones))

    def effective_threads(self) -> int:
        if self.threads > 0:
            return self.threads
        return os.cpu_count() or 4

    def class_by_id(self, class_id: int) -> ClassSpec | None:
        for cls_spec in self.classes:
            if cls_spec.id == class_id:
                return cls_spec
        return None
