import numpy as np

from chili_analyzer.cli import parse_wita_epoch
from chili_analyzer.config import AnalyzerConfig
from chili_analyzer.inference import parse_rtdetr_outputs
from chili_analyzer.spatiotemporal import (
    BoundingBox,
    RawDetection,
    SessionDetections,
    build_spatiotemporal_report,
)


def _sample_det(
    class_id: int, name: str, maturity_index: float, x1: float, y1: float
) -> RawDetection:
    return RawDetection(
        class_id=class_id,
        class_name=name,
        maturity_index=maturity_index,
        confidence=0.9,
        bbox=BoundingBox(x1=x1, y1=y1, x2=x1 + 0.1, y2=y1 + 0.15),
    )


def test_tracks_same_chili_and_estimates_ripening_rate():
    cfg = AnalyzerConfig()
    day1_epoch = 1_700_000_000
    sessions = [
        SessionDetections(
            date="2026-11-15",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch,
            image_path="2026-11-15/080000_foto.jpg",
            detections=[_sample_det(0, "Mentah", 0.0, 0.2, 0.3)],
        ),
        SessionDetections(
            date="2026-11-16",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch + 86400,
            image_path="2026-11-16/080000_foto.jpg",
            detections=[_sample_det(1, "Setengah Matang", 0.5, 0.205, 0.302)],
        ),
    ]

    report = build_spatiotemporal_report(sessions, "2026-11-16", cfg, day1_epoch + 86400)
    assert report.total_tracks == 1
    track = report.tracks[0]
    assert track.track_id == "CHILI-001"
    assert track.observation_count == 2
    assert track.initial_stage == "Mentah"
    assert track.current_stage == "Setengah Matang"
    assert track.rate_per_day == 0.5
    assert track.estimated_days_to_ripe == 1.0
    assert report.total_detections_on_target_date == 1


def test_handles_empty_sessions_cleanly():
    cfg = AnalyzerConfig()
    report = build_spatiotemporal_report([], "2026-11-16", cfg, 1_700_000_000)
    assert report.total_tracks == 0
    assert report.total_detections_on_target_date == 0
    assert report.average_rate_per_day is None


def test_parse_wita_epoch_matches_utc_plus_8():
    assert parse_wita_epoch("1970-01-01", "080000") == 0
    assert parse_wita_epoch("2026-11-16", "080000") is not None
    assert parse_wita_epoch("2026-11-16", "250000") is None


def test_parse_rtdetr_outputs_supports_merged_and_split_tensors():
    cfg = AnalyzerConfig()

    # Format 1: [1, N, 4 + num_classes] (Ultralytics / merged)
    merged = np.array([[[0.5, 0.5, 0.2, 0.2, 0.1, 0.85, 0.05]]], dtype=np.float32)
    dets_merged = parse_rtdetr_outputs([merged], cfg)
    assert len(dets_merged) == 1
    assert dets_merged[0].class_id == 1
    assert dets_merged[0].class_name == "Setengah Matang"

    # Format 2: split pred_logits + pred_boxes
    logits = np.array([[[0.05, 0.1, 0.9]]], dtype=np.float32)
    boxes = np.array([[[320.0, 320.0, 64.0, 128.0]]], dtype=np.float32)
    dets_split = parse_rtdetr_outputs([logits, boxes], cfg)
    assert len(dets_split) == 1
    assert dets_split[0].class_id == 2
    assert dets_split[0].class_name == "Matang"
    assert abs(dets_split[0].bbox.x1 - 0.45) < 1e-5
    assert abs(dets_split[0].bbox.y1 - 0.40) < 1e-5

