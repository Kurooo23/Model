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
    return [
        ClassSpec(id=0, name="Mentah", maturity_index=0.0),
        ClassSpec(id=1, name="Setengah Matang", maturity_index=0.5),
        ClassSpec(id=2, name="Matang", maturity_index=1.0),
    ]


@dataclass
class AnalyzerConfig:
    model_path: str = "models/rtdetr_chili.onnx"
    input_width: int = 640
    input_height: int = 640
    confidence_threshold: float = 0.45
    iou_match_threshold: float = 0.25
    max_centroid_distance: float = 0.15
    threads: int = 0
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
            input_width=int(data.get("inputWidth", 640)),
            input_height=int(data.get("inputHeight", 640)),
            confidence_threshold=float(data.get("confidenceThreshold", 0.45)),
            iou_match_threshold=float(data.get("iouMatchThreshold", 0.25)),
            max_centroid_distance=float(data.get("maxCentroidDistance", 0.15)),
            threads=int(data.get("threads", 0)),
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

