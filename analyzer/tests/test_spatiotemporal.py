import json

import cv2
import numpy as np

from chili_analyzer.cli import main as cli_main
from chili_analyzer.cli import parse_wita_epoch, scan_captured_frames
from chili_analyzer.color_analysis import (
    analyze_chili_color,
    apply_detection_overrides,
    apply_polygon_roi,
    auto_white_balance,
    classify_maturity_stage,
    compute_color_index,
    normalize_variety_maturity_index,
    render_grabcut_overlay,
)
from chili_analyzer.config import AnalyzerConfig, ClassSpec, PotZone
from chili_analyzer.inference import RtDetrEngine, parse_rtdetr_outputs
from chili_analyzer.spatiotemporal import (
    BoundingBox,
    RawDetection,
    SessionDetections,
    build_spatiotemporal_report,
)


def _sample_det(
    class_id: int,
    name: str,
    maturity_index: float,
    x1: float,
    y1: float,
    is_anomaly: bool = False,
) -> RawDetection:
    return RawDetection(
        class_id=class_id,
        class_name=name,
        maturity_index=maturity_index,
        confidence=0.9,
        bbox=BoundingBox(x1=x1, y1=y1, x2=x1 + 0.1, y2=y1 + 0.15),
        is_anomaly=is_anomaly,
    )


def test_tracks_same_chili_and_estimates_ripening_rate_toward_color_index_40():
    cfg = AnalyzerConfig()
    day1_epoch = 1_700_000_000
    sessions = [
        SessionDetections(
            date="2026-11-15",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch,
            image_path="2026-11-15/080000_foto.jpg",
            detections=[_sample_det(0, "Mentah", -10.0, 0.2, 0.3)],
        ),
        SessionDetections(
            date="2026-11-16",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch + 86400,
            image_path="2026-11-16/080000_foto.jpg",
            detections=[_sample_det(1, "Setengah Matang", 15.0, 0.205, 0.302)],
        ),
    ]

    report = build_spatiotemporal_report(sessions, "2026-11-16", cfg, day1_epoch + 86400)
    assert report.harvest_target_index == 40.0
    assert report.total_tracks == 1
    track = report.tracks[0]
    assert track.track_id == "CHILI-001"
    assert track.observation_count == 2
    assert track.initial_stage == "Mentah"
    assert track.current_stage == "Setengah Matang"
    assert track.rate_per_day == 25.0
    # Persamaan (2.5): (40.0 - 15.0) / 25.0 = 1.0 hari menuju panen optimal (Itarget = 40)
    assert track.estimated_days_to_ripe == 1.0
    assert report.total_detections_on_target_date == 1


def test_color_index_formula_and_per_pot_bara_vs_pelita_normalization():
    # Persamaan (2.3): Im = (1000 * a*_avg) / (L*_avg * b*_avg)
    assert compute_color_index(50.0, -20.0, 25.0) == -16.0
    assert classify_maturity_stage(-16.0, is_anomaly=False) == (0, "Mentah")

    assert compute_color_index(60.0, 18.0, 30.0) == 10.0
    assert classify_maturity_stage(10.0, is_anomaly=False) == (1, "Setengah Matang")

    assert compute_color_index(40.0, 64.0, 40.0) == 40.0
    assert classify_maturity_stage(40.0, is_anomaly=False) == (2, "Matang")

    # Normalisasi varietas ke skala 40:
    # Pot Bara (ripe_ref=35): Im_raw = 35 -> (35 / 35) * 40 = 40.0 (Matang)
    bara_norm = normalize_variety_maturity_index(35.0, ripe_ref_index=35.0, harvest_target_index=40.0)
    assert bara_norm == 40.0
    assert classify_maturity_stage(bara_norm, is_anomaly=False) == (2, "Matang")

    # Pot Pelita (ripe_ref=40): Im_raw = 35 -> (35 / 40) * 40 = 35.0 (Setengah Matang)
    pelita_norm = normalize_variety_maturity_index(35.0, ripe_ref_index=40.0, harvest_target_index=40.0)
    assert pelita_norm == 35.0
    assert classify_maturity_stage(pelita_norm, is_anomaly=False) == (1, "Setengah Matang")

    # Guard penyebut negatif/nol: cabai hijau di bayangan (a* < 0, b* < 0) tetap negatif (tidak flip ke Matang)
    assert compute_color_index(32.0, -6.0, -3.5) < 0.0
    assert compute_color_index(65.0, 27.0, -1.4) >= 40.0
    assert isinstance(compute_color_index(0.0, 10.0, 0.0), float)


def test_pot_zone_assigns_bara_and_pelita_differently_on_same_color():
    cfg = AnalyzerConfig(
        pot_zones=[
            PotZone(id="Pot A", variety="bara", x_min=0.0, x_max=0.36, ripe_ref_index=35.0),
            PotZone(id="Pot B", variety="bara", x_min=0.36, x_max=0.69, ripe_ref_index=35.0),
            PotZone(id="Pot C", variety="pelita", x_min=0.69, x_max=1.0, ripe_ref_index=40.0),
        ]
    )
    # Citra sintetis dengan 2 cabai warna identik (merah cerah: Im_raw ~ 36) di Pot A (Bara) & Pot C (Pelita)
    img = np.full((200, 300, 3), (145, 145, 145), dtype=np.uint8)
    # Cabai di Pot A (kiri, cx ~ 0.18) dan Pot C (kanan, cx ~ 0.82)
    cv2.ellipse(img, (54, 100), (14, 36), 0, 0, 360, (35, 36, 185), -1)
    cv2.ellipse(img, (246, 100), (14, 36), 0, 0, 360, (35, 36, 185), -1)

    res_bara = analyze_chili_color(img, BoundingBox(0.11, 0.28, 0.25, 0.72), cfg)
    res_pelita = analyze_chili_color(img, BoundingBox(0.75, 0.28, 0.89, 0.72), cfg)

    assert res_bara.pot_id == "Pot A" and res_bara.variety == "bara"
    assert res_pelita.pot_id == "Pot C" and res_pelita.variety == "pelita"
    assert res_bara.raw_maturity_index is not None and res_pelita.raw_maturity_index is not None
    assert abs(res_bara.raw_maturity_index - res_pelita.raw_maturity_index) < 1.0
    # Pot Bara diskalakan (40/35) sehingga Im_norm > Im_norm Pelita
    assert res_bara.maturity_index > res_pelita.maturity_index
    assert res_bara.stage == "Matang"
    assert res_pelita.stage == "Setengah Matang"


def test_juwita_variety_preset_handles_yellowish_white_unripe_and_bright_red_ripe():
    juwita_pot = PotZone.from_dict({"id": "Pot C", "variety": "juwita", "xMin": 0.69, "xMax": 1.0})
    assert juwita_pot.ripe_ref_index == 32.0
    assert juwita_pot.unripe_threshold_index == 4.0

    cfg = AnalyzerConfig(pot_zones=[juwita_pot])
    # Juwita muda (putih kekuningan, Im_norm < 4.0) -> tetap Mentah (bukan false Setengah Matang)
    img_young = np.full((200, 300, 3), (35, 130, 40), dtype=np.uint8)
    cv2.ellipse(img_young, (246, 100), (14, 36), 0, 0, 360, (130, 210, 215), -1)
    res_young = analyze_chili_color(img_young, BoundingBox(0.75, 0.28, 0.89, 0.72), cfg)
    assert res_young.variety == "juwita"
    assert res_young.stage == "Mentah"

    # Juwita matang (merah cerah menyala, Im_raw >= 32 -> Im_norm >= 40) -> Matang
    img_ripe = np.full((200, 300, 3), (35, 130, 40), dtype=np.uint8)
    cv2.ellipse(img_ripe, (246, 100), (14, 36), 0, 0, 360, (32, 32, 190), -1)
    res_ripe = analyze_chili_color(img_ripe, BoundingBox(0.75, 0.28, 0.89, 0.72), cfg)
    assert res_ripe.variety == "juwita"
    assert res_ripe.maturity_index >= 40.0
    assert res_ripe.stage == "Matang"


def test_excludes_anomaly_chili_from_harvest_projection():
    cfg = AnalyzerConfig()
    day1_epoch = 1_700_000_000
    sessions = [
        SessionDetections(
            date="2026-11-15",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch,
            image_path="2026-11-15/080000_foto.jpg",
            detections=[_sample_det(1, "Setengah Matang", 30.0, 0.2, 0.3)],
        ),
        SessionDetections(
            date="2026-11-16",
            session_time="08:00",
            timestamp_epoch_sec=day1_epoch + 86400,
            image_path="2026-11-16/080000_foto.jpg",
            detections=[_sample_det(3, "Anomali", 15.0, 0.205, 0.302, is_anomaly=True)],
        ),
    ]

    report = build_spatiotemporal_report(sessions, "2026-11-16", cfg, day1_epoch + 86400)
    track = report.tracks[0]
    assert track.is_anomaly is True
    assert track.rate_per_day is None
    assert track.estimated_days_to_ripe is None
    assert report.average_rate_per_day is None


def test_grabcut_separates_red_chili_from_green_leaf_background():
    cfg = AnalyzerConfig()
    # Citra sintetis 200x200: dinding netral pekarangan + area daun hijau di sekitar buah
    img = np.full((200, 200, 3), (145, 145, 145), dtype=np.uint8)
    cv2.rectangle(img, (55, 35), (145, 165), (35, 130, 40), -1)
    # Gambar cabai merah matang pekat di tengah daun (BGR: 45, 20, 160)
    cv2.ellipse(img, (100, 100), (18, 42), 0, 0, 360, (45, 20, 160), -1)

    bbox = BoundingBox(x1=0.38, y1=0.26, x2=0.62, y2=0.74)
    balanced = auto_white_balance(img)
    res = analyze_chili_color(balanced, bbox, cfg)

    assert res.is_anomaly is False
    assert res.foreground_pixels > 0
    assert res.maturity_index >= 40.0
    assert res.stage == "Matang"


def test_grabcut_classifies_green_unripe_chili_as_mentah():
    cfg = AnalyzerConfig()
    # Citra sintetis dengan dinding netral + cabai hijau mentah di tengah
    img = np.full((200, 200, 3), (150, 150, 150), dtype=np.uint8)
    cv2.ellipse(img, (100, 100), (18, 42), 0, 0, 360, (35, 145, 45), -1)

    bbox = BoundingBox(x1=0.38, y1=0.26, x2=0.62, y2=0.74)
    res = analyze_chili_color(img, bbox, cfg)

    assert res.is_anomaly is False
    assert res.foreground_pixels > 0
    assert res.maturity_index < 0.0
    assert res.stage == "Mentah"


def test_grabcut_classifies_dark_green_bara_chili_as_mentah_not_anomaly():
    cfg = AnalyzerConfig()
    # Cabai rawit Bara hijau tua pekat di area agak teduh (L* rendah, tapi chroma hijau C* tinggi)
    img = np.full((200, 200, 3), (150, 150, 150), dtype=np.uint8)
    cv2.ellipse(img, (100, 100), (18, 42), 0, 0, 360, (22, 58, 22), -1)

    bbox = BoundingBox(x1=0.38, y1=0.26, x2=0.62, y2=0.74)
    res = analyze_chili_color(img, bbox, cfg)

    assert res.is_anomaly is False
    assert res.foreground_pixels > 0
    assert res.maturity_index < -5.0
    assert res.stage == "Mentah"


def test_grabcut_flags_rotten_dark_chili_as_anomaly():
    cfg = AnalyzerConfig()
    # Latar daun hijau terang + cabai menghitam/busuk di tengah
    img = np.full((200, 200, 3), (60, 160, 70), dtype=np.uint8)
    cv2.ellipse(img, (100, 100), (18, 42), 0, 0, 360, (12, 12, 12), -1)

    bbox = BoundingBox(x1=0.38, y1=0.26, x2=0.62, y2=0.74)
    res = analyze_chili_color(img, bbox, cfg)

    assert res.is_anomaly is True
    assert res.stage == "Anomali"


def test_polygon_roi_masks_outside_pixels():
    img = np.full((100, 100, 3), 200, dtype=np.uint8)
    roi = [(0.2, 0.2), (0.8, 0.2), (0.8, 0.8), (0.2, 0.8)]
    masked = apply_polygon_roi(img, roi)
    assert int(masked[5, 5].sum()) == 0
    assert int(masked[50, 50].sum()) == 600


def test_rtdetr_engine_exposes_predict_method():
    assert hasattr(RtDetrEngine, "predict")


def test_render_grabcut_overlay_and_debug_panels(tmp_path):
    cfg = AnalyzerConfig()
    img_path = tmp_path / "sample.jpg"
    img = np.full((300, 400, 3), (35, 135, 45), dtype=np.uint8)
    cv2.ellipse(img, (140, 150), (20, 48), 0, 0, 360, (25, 35, 225), -1)
    cv2.ellipse(img, (270, 150), (20, 48), 0, 0, 360, (12, 12, 12), -1)
    cv2.imwrite(str(img_path), img)

    dets = [
        _sample_det(0, "cabai", 0.0, 0.27, 0.30),
        _sample_det(0, "cabai", 0.0, 0.60, 0.30),
    ]
    # Sesuaikan bbox ke ukuran elips
    dets[0].bbox = BoundingBox(x1=0.27, y1=0.30, x2=0.43, y2=0.70)
    dets[1].bbox = BoundingBox(x1=0.60, y1=0.30, x2=0.76, y2=0.70)

    out_overlay = tmp_path / "overlay_grabcut.jpg"
    debug_dir = tmp_path / "panels"
    render_grabcut_overlay(img_path, dets, cfg, out_overlay, debug_dir=debug_dir)

    assert out_overlay.exists()
    assert (debug_dir / "chili_01_grabcut.jpg").exists()
    assert (debug_dir / "chili_02_grabcut.jpg").exists()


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


def test_scan_captured_frames_supports_legacy_and_dated_photo_names(tmp_path):
    old_day = tmp_path / "2026-12-17"
    old_day.mkdir()
    (old_day / "131808_foto.jpg").write_bytes(b"old")

    new_day = tmp_path / "2026-12-18"
    new_day.mkdir()
    (new_day / "auto_18122026_130000_foto.jpg").write_bytes(b"auto")
    (new_day / "18122026_141154_foto.jpg").write_bytes(b"new")
    (new_day / "141154_video.mp4").write_bytes(b"vid")

    frames = scan_captured_frames(tmp_path, "2026-12-18")
    assert [f.relative_path for f in frames] == [
        "2026-12-17/131808_foto.jpg",
        "2026-12-18/auto_18122026_130000_foto.jpg",
        "2026-12-18/18122026_141154_foto.jpg",
    ]
    assert [f.session_time for f in frames] == ["13:18", "13:00", "14:11"]
    assert frames[0].timestamp_epoch_sec == parse_wita_epoch("2026-12-17", "131808")
    assert frames[1].timestamp_epoch_sec == parse_wita_epoch("2026-12-18", "130000")
    assert frames[2].timestamp_epoch_sec == parse_wita_epoch("2026-12-18", "141154")


def test_parse_rtdetr_outputs_supports_merged_and_split_tensors():
    # Default 1 kelas tunggal ('cabai') sesuai Proposal TA Tabel 3.6
    single_cfg = AnalyzerConfig()
    merged_single = np.array([[[0.5, 0.5, 0.2, 0.2, 0.88]]], dtype=np.float32)
    dets_single = parse_rtdetr_outputs([merged_single], single_cfg)
    assert len(dets_single) == 1
    assert dets_single[0].class_id == 0
    assert dets_single[0].class_name == "cabai"

    # Format 0: [1, N, 6] = [cx, cy, w, h, conf, class_id] (ekspor ONNX Ultralytics 8.4.260 RT-DETR-l)
    merged_six = np.array([[[0.7087, 0.4397, 0.0288, 0.0680, 0.9017, 0.0]]], dtype=np.float32)
    dets_six = parse_rtdetr_outputs([merged_six], single_cfg)
    assert len(dets_six) == 1
    assert dets_six[0].class_id == 0
    assert dets_six[0].class_name == "cabai"
    assert abs(dets_six[0].confidence - 0.9017) < 1e-4

    # Pastikan class_id tidak pernah salah dianggap sebagai skor kelas saat class_id > conf
    merged_six_cls = np.array([[[0.5, 0.5, 0.1, 0.1, 0.80, 1.0]]], dtype=np.float32)
    dets_six_cls = parse_rtdetr_outputs([merged_six_cls], single_cfg)
    assert len(dets_six_cls) == 1
    assert abs(dets_six_cls[0].confidence - 0.80) < 1e-4
    assert dets_six_cls[0].class_id == 1

    # Kompatibilitas multi-kelas bila model menyediakan >1 kelas
    multi_cfg = AnalyzerConfig(
        classes=[
            ClassSpec(id=0, name="Mentah", maturity_index=-10.0),
            ClassSpec(id=1, name="Setengah Matang", maturity_index=20.0),
            ClassSpec(id=2, name="Matang", maturity_index=45.0),
        ]
    )
    # Format 1: [1, N, 4 + num_classes] (Ultralytics / merged)
    merged = np.array([[[0.5, 0.5, 0.2, 0.2, 0.1, 0.85, 0.05]]], dtype=np.float32)
    dets_merged = parse_rtdetr_outputs([merged], multi_cfg)
    assert len(dets_merged) == 1
    assert dets_merged[0].class_id == 1
    assert dets_merged[0].class_name == "Setengah Matang"

    # Format 2: split pred_logits + pred_boxes
    logits = np.array([[[0.05, 0.1, 0.9]]], dtype=np.float32)
    boxes = np.array([[[320.0, 320.0, 64.0, 128.0]]], dtype=np.float32)
    dets_split = parse_rtdetr_outputs([logits, boxes], multi_cfg)
    assert len(dets_split) == 1
    assert dets_split[0].class_id == 2
    assert dets_split[0].class_name == "Matang"
    assert abs(dets_split[0].bbox.x1 - 0.45) < 1e-5
    assert abs(dets_split[0].bbox.y1 - 0.40) < 1e-5


def test_recompute_local_enriches_manual_box_and_preserves_auto_detections(tmp_path):
    captures_dir = tmp_path / "captures"
    day_dir = captures_dir / "2026-12-28"
    day_dir.mkdir(parents=True)
    output_dir = tmp_path / "results"
    output_dir.mkdir()

    # Citra sintetis dengan latar daun hijau + 1 cabai merah matang di tengah
    img_path = day_dir / "28122026_080000_foto.jpg"
    img = np.full((240, 320, 3), (35, 135, 45), dtype=np.uint8)
    cv2.ellipse(img, (160, 120), (18, 44), 0, 0, 360, (30, 25, 215), -1)
    cv2.imwrite(str(img_path), img)

    # Simulasikan hasil RT-DETR (auto) yang sudah ada sebelumnya di results/2026-12-28.json
    existing_report = {
        "targetDate": "2026-12-28",
        "sessions": [
            {
                "date": "2026-12-28",
                "sessionTime": "08:00",
                "timestampEpochSec": parse_wita_epoch("2026-12-28", "080000"),
                "imagePath": "2026-12-28/28122026_080000_foto.jpg",
                "detections": [
                    {
                        "classId": 0,
                        "className": "Mentah",
                        "maturityIndex": -12.0,
                        "confidence": 0.88,
                        "bbox": {"x1": 0.05, "y1": 0.05, "x2": 0.15, "y2": 0.20},
                        "isAnomaly": False,
                        "source": "auto",
                    }
                ],
            }
        ],
    }
    (output_dir / "2026-12-28.json").write_text(json.dumps(existing_report), encoding="utf-8")

    # Tambahkan 1 kotak manual pada buah cabai merah di tengah
    manual_file = output_dir / "manual_boxes.json"
    manual_file.write_text(
        json.dumps(
            [
                {
                    "id": "manual-001",
                    "date": "2026-12-28",
                    "sessionTime": "08:00",
                    "imagePath": "2026-12-28/28122026_080000_foto.jpg",
                    "bbox": {"x1": 0.40, "y1": 0.25, "x2": 0.60, "y2": 0.75},
                }
            ]
        ),
        encoding="utf-8",
    )

    rc = cli_main(
        [
            "recompute-local",
            "--captures-dir",
            str(captures_dir),
            "--output-dir",
            str(output_dir),
            "--date",
            "2026-12-28",
            "--manual-boxes",
            str(manual_file),
        ]
    )
    assert rc == 0

    updated = json.loads((output_dir / "2026-12-28.json").read_text(encoding="utf-8"))
    assert updated["totalTracks"] == 2
    obs_list = [t["observations"][0] for t in updated["tracks"]]
    manual_obs = [o for o in obs_list if o.get("source") == "manual"]
    auto_obs = [o for o in obs_list if o.get("source") == "auto"]
    assert len(auto_obs) == 1
    assert len(manual_obs) == 1
    assert manual_obs[0]["manualId"] == "manual-001"
    assert manual_obs[0]["stage"] == "Matang"
    assert manual_obs[0]["maturityIndex"] >= 40.0
    assert updated["sessions"][0]["segmentedImageUrl"].startswith("/results/overlays/")
    overlay_name = updated["sessions"][0]["segmentedImageUrl"].split("/")[-1]
    assert (output_dir / "overlays" / overlay_name).exists()

    # Hapus kotak manual -> recompute harus menghilangkan track manual dan mempertahankan track auto
    manual_file.write_text("[]", encoding="utf-8")
    rc2 = cli_main(
        [
            "recompute-local",
            "--captures-dir",
            str(captures_dir),
            "--output-dir",
            str(output_dir),
            "--date",
            "2026-12-28",
            "--manual-boxes",
            str(manual_file),
        ]
    )
    assert rc2 == 0
    after_delete = json.loads((output_dir / "2026-12-28.json").read_text(encoding="utf-8"))
    assert after_delete["totalTracks"] == 1
    assert after_delete["tracks"][0]["observations"][0]["source"] == "auto"


def test_recompute_local_recalculates_auto_detections_when_pot_variety_changes(tmp_path):
    captures_dir = tmp_path / "captures"
    day_dir = captures_dir / "2026-12-29"
    day_dir.mkdir(parents=True)
    output_dir = tmp_path / "results"
    output_dir.mkdir()

    # Cabai merah di Pot A (kiri, cx ~ 0.18) dengan Im_raw ~ 36 (Matang untuk Bara/Juwita, Setengah Matang untuk Pelita)
    img_path = day_dir / "29122026_080000_foto.jpg"
    img = np.full((200, 300, 3), (145, 145, 145), dtype=np.uint8)
    cv2.ellipse(img, (54, 100), (14, 36), 0, 0, 360, (35, 36, 185), -1)
    cv2.imwrite(str(img_path), img)

    existing_report = {
        "targetDate": "2026-12-29",
        "sessions": [
            {
                "date": "2026-12-29",
                "sessionTime": "08:00",
                "timestampEpochSec": parse_wita_epoch("2026-12-29", "080000"),
                "imagePath": "2026-12-29/29122026_080000_foto.jpg",
                "detections": [
                    {
                        "classId": 0,
                        "className": "cabai",
                        "maturityIndex": 0.0,
                        "confidence": 0.92,
                        "bbox": {"x1": 0.11, "y1": 0.28, "x2": 0.25, "y2": 0.72},
                        "isAnomaly": False,
                        "source": "auto",
                    }
                ],
            }
        ],
    }
    (output_dir / "2026-12-29.json").write_text(json.dumps(existing_report), encoding="utf-8")

    cfg_path = tmp_path / "config.json"

    # 1) Tandai Pot A sebagai Pelita -> Setengah Matang
    cfg_path.write_text(
        json.dumps(
            {
                "potZones": [
                    {"id": "Pot A", "variety": "pelita", "xMin": 0.0, "xMax": 0.36},
                    {"id": "Pot B", "variety": "bara", "xMin": 0.36, "xMax": 0.69},
                    {"id": "Pot C", "variety": "juwita", "xMin": 0.69, "xMax": 1.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert (
        cli_main(
            [
                "recompute-local",
                "--config",
                str(cfg_path),
                "--captures-dir",
                str(captures_dir),
                "--output-dir",
                str(output_dir),
                "--date",
                "2026-12-29",
            ]
        )
        == 0
    )
    rep_pelita = json.loads((output_dir / "2026-12-29.json").read_text(encoding="utf-8"))
    obs_pelita = rep_pelita["tracks"][0]["observations"][0]
    assert obs_pelita["variety"] == "pelita"
    assert obs_pelita["stage"] == "Setengah Matang"

    # 2) Ubah Pot A menjadi Bara -> otomatis dihitung ulang menjadi Matang
    cfg_path.write_text(
        json.dumps(
            {
                "potZones": [
                    {"id": "Pot A", "variety": "bara", "xMin": 0.0, "xMax": 0.36},
                    {"id": "Pot B", "variety": "pelita", "xMin": 0.36, "xMax": 0.69},
                    {"id": "Pot C", "variety": "juwita", "xMin": 0.69, "xMax": 1.0},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert (
        cli_main(
            [
                "recompute-local",
                "--config",
                str(cfg_path),
                "--captures-dir",
                str(captures_dir),
                "--output-dir",
                str(output_dir),
                "--date",
                "2026-12-29",
            ]
        )
        == 0
    )
    rep_bara = json.loads((output_dir / "2026-12-29.json").read_text(encoding="utf-8"))
    obs_bara = rep_bara["tracks"][0]["observations"][0]
    assert obs_bara["variety"] == "bara"
    assert obs_bara["stage"] == "Matang"
    assert obs_bara["maturityIndex"] > obs_pelita["maturityIndex"]


def test_recompute_local_applies_session_pot_zones_override_without_affecting_other_sessions(tmp_path):
    captures_dir = tmp_path / "captures"
    day_dir = captures_dir / "2026-12-30"
    day_dir.mkdir(parents=True)
    output_dir = tmp_path / "results"
    output_dir.mkdir()

    # Dua sesi pada tanggal yang sama (08:00 dan 13:00) dengan warna cabai merah identik (Im_raw ~ 36) di sisi kiri (cx ~ 0.18)
    img = np.full((200, 300, 3), (145, 145, 145), dtype=np.uint8)
    cv2.ellipse(img, (54, 100), (14, 36), 0, 0, 360, (35, 36, 185), -1)
    cv2.imwrite(str(day_dir / "30122026_080000_foto.jpg"), img)
    cv2.imwrite(str(day_dir / "30122026_130000_foto.jpg"), img)

    existing_report = {
        "targetDate": "2026-12-30",
        "sessions": [
            {
                "date": "2026-12-30",
                "sessionTime": "08:00",
                "timestampEpochSec": parse_wita_epoch("2026-12-30", "080000"),
                "imagePath": "2026-12-30/30122026_080000_foto.jpg",
                "detections": [
                    {
                        "classId": 0,
                        "className": "cabai",
                        "maturityIndex": 0.0,
                        "confidence": 0.92,
                        "bbox": {"x1": 0.11, "y1": 0.28, "x2": 0.25, "y2": 0.72},
                        "isAnomaly": False,
                        "source": "auto",
                    }
                ],
            },
            {
                "date": "2026-12-30",
                "sessionTime": "13:00",
                "timestampEpochSec": parse_wita_epoch("2026-12-30", "130000"),
                "imagePath": "2026-12-30/30122026_130000_foto.jpg",
                "detections": [
                    {
                        "classId": 0,
                        "className": "cabai",
                        "maturityIndex": 0.0,
                        "confidence": 0.92,
                        "bbox": {"x1": 0.11, "y1": 0.28, "x2": 0.25, "y2": 0.72},
                        "isAnomaly": False,
                        "source": "auto",
                    }
                ],
            },
        ],
    }
    (output_dir / "2026-12-30.json").write_text(json.dumps(existing_report), encoding="utf-8")

    # Default global: Pot C (kiri, 0–40%) = umum (ref 40).
    # Khusus sesi 13:00, Pot C di-edit menjadi bara (ref 35) dengan batas geser ke 0.42
    spz_path = output_dir / "session_pot_zones.json"
    spz_path.write_text(
        json.dumps(
            {
                "2026-12-30|13:00": [
                    {"id": "Pot C", "variety": "bara", "xMin": 0.0, "xMax": 0.42},
                    {"id": "Pot B", "variety": "bara", "xMin": 0.42, "xMax": 0.78},
                    {"id": "Pot A", "variety": "pelita", "xMin": 0.78, "xMax": 1.0},
                ]
            }
        ),
        encoding="utf-8",
    )

    rc = cli_main(
        [
            "recompute-local",
            "--captures-dir",
            str(captures_dir),
            "--output-dir",
            str(output_dir),
            "--date",
            "2026-12-30",
            "--session-pot-zones",
            str(spz_path),
        ]
    )
    assert rc == 0

    rep = json.loads((output_dir / "2026-12-30.json").read_text(encoding="utf-8"))
    obs_by_time = {o["sessionTime"]: o for o in rep["tracks"][0]["observations"]}
    assert obs_by_time["08:00"]["potId"] == "Pot C"
    assert obs_by_time["08:00"]["variety"] == "umum"
    assert obs_by_time["08:00"]["stage"] == "Setengah Matang"
    assert obs_by_time["13:00"]["potId"] == "Pot C"
    assert obs_by_time["13:00"]["variety"] == "bara"
    assert obs_by_time["13:00"]["stage"] == "Matang"


def test_default_pot_zones_match_marked_cba_layout_and_sync_all_dates_flag():
    from chili_analyzer.cli import build_parser

    cfg = AnalyzerConfig()
    assert [(z.id, z.variety, z.x_min, z.x_max) for z in cfg.pot_zones] == [
        ("Pot C", "umum", 0.0, 0.4),
        ("Pot B", "bara", 0.4, 0.77),
        ("Pot A", "pelita", 0.77, 1.0),
    ]
    args = build_parser().parse_args(["sync-manual", "--all-dates", "--date", "2026-12-31"])
    assert args.command == "sync-manual"
    assert args.all_dates is True
    assert args.date == "2026-12-31"


def test_detection_overrides_delete_and_toggle_anomaly():
    cfg = AnalyzerConfig()
    # 1) Kotak anomali di Pot A (x ~ 0.90) yang sebenarnya cabai mentah (Im = -15.0)
    det_anom = _sample_det(3, "Anomali", -15.0, 0.85, 0.30, is_anomaly=True)
    # 2) Kotak false positive (kayu di pinggir kanan x ~ 0.97)
    det_fp = _sample_det(1, "Setengah Matang", 12.0, 0.95, 0.32, is_anomaly=False)
    # 3) Kotak normal di Pot B (x ~ 0.50) yang ditandai anomali manual
    det_norm = _sample_det(0, "Mentah", -10.0, 0.48, 0.25, is_anomaly=False)

    overrides = [
        {"bbox": {"x1": 0.85, "y1": 0.30, "x2": 0.95, "y2": 0.45}, "action": "not_anomaly"},
        {"bbox": {"x1": 0.95, "y1": 0.32, "x2": 1.00, "y2": 0.47}, "action": "delete"},
        {"bbox": {"x1": 0.48, "y1": 0.25, "x2": 0.58, "y2": 0.40}, "action": "mark_anomaly"},
    ]

    updated = apply_detection_overrides([det_anom, det_fp, det_norm], overrides, cfg)
    assert len(updated) == 2

    # det_anom berubah menjadi Mentah (bukan Anomali)
    assert updated[0].is_anomaly is False
    assert updated[0].class_name == "Mentah"
    assert updated[0].class_id == 0

    # det_fp dihapus; det_norm berubah menjadi Anomali
    assert updated[1].is_anomaly is True
    assert updated[1].class_name == "Anomali"
    assert updated[1].class_id == 3


def test_dedupe_auto_against_manual_prevents_manual_box_duplication():
    from chili_analyzer.cloud_worker import _dedupe_auto_against_manual

    auto_real = _sample_det(0, "Mentah", -12.0, 0.20, 0.30)
    # Simulasi kotak manual yang sempat ter-load sebagai 'auto' dari chili_observations (2x duplikat)
    leaked_manual_1 = _sample_det(0, "Mentah", -18.0, 0.70, 0.12)
    leaked_manual_2 = _sample_det(0, "Mentah", -18.0, 0.70, 0.12)
    manual_box = RawDetection(
        class_id=0,
        class_name="cabai",
        maturity_index=0.0,
        confidence=1.0,
        bbox=BoundingBox(x1=0.70, y1=0.12, x2=0.80, y2=0.27),
        source="manual",
        manual_id="m-1",
    )

    cleaned = _dedupe_auto_against_manual(
        [auto_real, leaked_manual_1, leaked_manual_2], [manual_box]
    )
    assert len(cleaned) == 1
    assert abs(cleaned[0].bbox.x1 - 0.20) < 1e-6


def test_select_manual_raw_carries_forward_earlier_manual_boxes_unless_rtdetr_detected():
    from chili_analyzer.cloud_worker import _select_manual_raw_for_session

    all_rows = [
        # Kotak manual dari sesi pagi 08:09: buah 1 (tidak terdeteksi RT-DETR di 13:13) & buah 2 (terdeteksi RT-DETR di 13:13)
        {
            "id": "m-keep",
            "capture_date": "2027-01-01",
            "session_time": "08:09",
            "bbox_x1": 0.75,
            "bbox_y1": 0.68,
            "bbox_x2": 0.80,
            "bbox_y2": 0.77,
        },
        {
            "id": "m-already-auto",
            "capture_date": "2027-01-01",
            "session_time": "08:09",
            "bbox_x1": 0.20,
            "bbox_y1": 0.30,
            "bbox_x2": 0.30,
            "bbox_y2": 0.45,
        },
    ]
    # Pada sesi 13:13, RT-DETR berhasil mendeteksi buah 2 (0.20..0.30), tapi tidak buah 1 (0.75..0.80)
    auto_1313 = [_sample_det(0, "Mentah", -10.0, 0.20, 0.30)]

    selected = _select_manual_raw_for_session(all_rows, "2027-01-01", "13:13", auto_1313)
    assert [d.manual_id for d in selected] == ["m-keep"]


def test_delete_overrides_carry_forward_to_suppress_false_positives_in_later_sessions():
    from chili_analyzer.cloud_worker import _select_auto_delete_overrides_for_session

    overrides = [
        {"capture_date": "2027-01-01", "session_time": "13:13", "action": "delete", "bbox_x1": 0.33, "bbox_y1": 0.04, "bbox_x2": 0.34, "bbox_y2": 0.08},
        {"capture_date": "2027-01-01", "session_time": "13:13", "action": "not_anomaly", "bbox_x1": 0.80, "bbox_y1": 0.30, "bbox_x2": 0.82, "bbox_y2": 0.35},
    ]
    carried = _select_auto_delete_overrides_for_session(overrides, "2027-01-01", "17:12")
    assert len(carried) == 1
    assert carried[0]["action"] == "delete"
    # Pastikan warisan lintas hari juga aktif untuk besok pagi (2027-01-02 08:00)
    carried_next_day = _select_auto_delete_overrides_for_session(overrides, "2027-01-02", "08:00")
    assert len(carried_next_day) == 1

    from chili_analyzer.cloud_worker import _wita_slot_name

    assert _wita_slot_name("08:09") == "pagi"
    assert _wita_slot_name("12:43") is None
    assert _wita_slot_name("13:13") == "siang"
    assert _wita_slot_name("17:12") == "sore"
    assert _wita_slot_name("20:52") is None


def test_closed_track_id_is_never_reused_for_new_manual_or_auto_chili():
    """Jika buah cabai ditutup/dipetik (delete override di sesi tertentu), track lama
    tetap tersimpan dengan ID aslinya, dan buah baru di dekatnya wajib mendapat ID baru."""
    cfg = AnalyzerConfig()
    old_box = BoundingBox(0.60, 0.20, 0.62, 0.26)
    nearby_new_box = BoundingBox(0.61, 0.21, 0.63, 0.27)  # Sangat dekat (< 0.15 centroid distance)

    sessions = [
        SessionDetections(
            date="2027-01-01",
            session_time="08:09",
            timestamp_epoch_sec=1798762140,
            image_path="s1.jpg",
            detections=[
                RawDetection(
                    class_id=0,
                    class_name="Mentah",
                    maturity_index=-10.0,
                    confidence=0.85,
                    bbox=old_box,
                )
            ],
        ),
        SessionDetections(
            date="2027-01-02",
            session_time="13:07",
            timestamp_epoch_sec=1798866420,
            image_path="s2.jpg",
            detections=[],  # CHILI-001 ditutup/dipetik pada sesi ini
        ),
        SessionDetections(
            date="2027-01-02",
            session_time="17:02",
            timestamp_epoch_sec=1798880520,
            image_path="s3.jpg",
            detections=[
                RawDetection(
                    class_id=0,
                    class_name="Mentah",
                    maturity_index=-18.0,
                    confidence=1.0,
                    bbox=nearby_new_box,
                    source="manual",
                    manual_id="new-m-1",
                )
            ],
        ),
    ]

    report = build_spatiotemporal_report(
        sessions=sessions,
        target_date="2027-01-02",
        config=cfg,
        generated_at_epoch_sec=1798880600,
        closed_override_events=[("2027-01-02", "13:07", old_box)],
    )

    assert report.total_tracks == 2
    t1, t2 = report.tracks[0], report.tracks[1]
    assert t1.track_id == "CHILI-001"
    assert t1.observation_count == 1
    assert t2.track_id == "CHILI-002"
    assert t2.observation_count == 1
    assert t2.observations[0].manual_id == "new-m-1"


def test_repositioning_manual_box_in_same_session_keeps_same_track_id():
    """Menghapus kotak warisan yang sedikit meleset lalu menggambar ulang kotak manual
    pengganti pada SESI YANG SAMA (mis. CHILI-029) harus mempertahankan ID lama, bukan buat ID baru."""
    from chili_analyzer.cloud_worker import _extract_closed_override_events

    overrides = [
        {
            "capture_date": "2027-01-02",
            "session_time": "13:07",
            "bbox_x1": 0.805,
            "bbox_y1": 0.466,
            "bbox_x2": 0.819,
            "bbox_y2": 0.490,
            "action": "delete",
        }
    ]
    manuals = [
        {
            "capture_date": "2027-01-02",
            "session_time": "13:07",
            "bbox_x1": 0.800,
            "bbox_y1": 0.477,
            "bbox_x2": 0.813,
            "bbox_y2": 0.499,
        }
    ]
    # Karena ada kotak manual pengganti di sesi yang sama dan dekat, track TIDAK ditutup permanen
    events = _extract_closed_override_events(overrides, manuals)
    assert events == []

    # Namun jika tidak ada kotak pengganti di sesi itu (buah dipetik), event penutupan tetap aktif
    events_picked = _extract_closed_override_events(overrides, [])
    assert len(events_picked) == 1

    # Kasus hapus kotak manual dobel ketika deteksi AUTO RT-DETR sudah ada di posisi yang sama:
    # track lama tetap terbuka dan menyambung ke deteksi auto (tidak pecah jadi ID baru)
    cfg = AnalyzerConfig()
    old_manual = BoundingBox(0.323, 0.027, 0.333, 0.061)
    auto_same_fruit = BoundingBox(0.318, 0.023, 0.326, 0.064)
    rep = build_spatiotemporal_report(
        sessions=[
            SessionDetections(
                date="2027-01-02",
                session_time="08:11",
                timestamp_epoch_sec=1798848660,
                image_path="s1.jpg",
                detections=[
                    RawDetection(0, "Mentah", -11.9, 1.0, old_manual, source="manual", manual_id="m1")
                ],
            ),
            SessionDetections(
                date="2027-01-02",
                session_time="13:07",
                timestamp_epoch_sec=1798866420,
                image_path="s2.jpg",
                detections=[
                    RawDetection(0, "Mentah", -11.6, 0.75, auto_same_fruit, source="auto")
                ],
            ),
        ],
        target_date="2027-01-02",
        config=cfg,
        generated_at_epoch_sec=1798866500,
        closed_override_events=[("2027-01-02", "13:07", old_manual)],
    )
    assert rep.total_tracks == 1
    assert rep.tracks[0].track_id == "CHILI-001"
    assert rep.tracks[0].observation_count == 2


def test_hungarian_matching_prevents_id_swaps_when_pot_shifts_slightly():
    """Dua cabai bertetangga (mis. CHILI-019 kiri & CHILI-026 kanan) yang sama-sama
    bergeser sedikit ke kiri saat pot dipindah kembali tidak boleh bertukar ID."""
    cfg = AnalyzerConfig()
    # Sesi 1: kiri (0.686..0.698) & kanan (0.697..0.709)
    b_left_1 = BoundingBox(0.686, 0.115, 0.698, 0.151)
    b_right_1 = BoundingBox(0.697, 0.130, 0.709, 0.168)
    # Sesi 2: keduanya geser ke kiri ~0.008 (sehingga kanan baru agak dekat posisi kiri lama!)
    b_left_2 = BoundingBox(0.676, 0.108, 0.688, 0.142)
    b_right_2 = BoundingBox(0.692, 0.118, 0.704, 0.154)

    rep = build_spatiotemporal_report(
        sessions=[
            SessionDetections(
                date="2027-01-02",
                session_time="08:11",
                timestamp_epoch_sec=1798848660,
                image_path="s1.jpg",
                detections=[
                    RawDetection(0, "Mentah", -15.0, 0.85, b_left_1),
                    RawDetection(0, "Mentah", -16.0, 0.85, b_right_1),
                ],
            ),
            SessionDetections(
                date="2027-01-02",
                session_time="13:07",
                timestamp_epoch_sec=1798866420,
                image_path="s2.jpg",
                detections=[
                    RawDetection(0, "Mentah", -14.5, 0.85, b_right_2),
                    RawDetection(0, "Mentah", -15.5, 0.85, b_left_2),
                ],
            ),
        ],
        target_date="2027-01-02",
        config=cfg,
        generated_at_epoch_sec=1798866500,
    )

    assert rep.total_tracks == 2
    t_left, t_right = rep.tracks[0], rep.tracks[1]
    # Kiri tetap kiri, kanan tetap kanan (tidak tertukar!)
    assert t_left.observations[1].bbox == b_left_2
    assert t_right.observations[1].bbox == b_right_2


def test_pinned_track_id_preserves_id_even_on_large_edit_move():
    """Saat pengguna menggeser kotak jauh (> 0.045) lewat tombol Edit Posisi / Ukuran
    (mis. CHILI-025 digeser 0.065), pinned_track_id memastikan track tetap menyatu sebagai CHILI-001."""
    cfg = AnalyzerConfig()
    old_box = BoundingBox(0.749, 0.677, 0.797, 0.768)
    moved_far_box = BoundingBox(0.776, 0.740, 0.826, 0.824)  # dist = 0.065 > 0.045

    rep = build_spatiotemporal_report(
        sessions=[
            SessionDetections(
                date="2027-01-02",
                session_time="13:07",
                timestamp_epoch_sec=1798866420,
                image_path="s1.jpg",
                detections=[
                    RawDetection(0, "Mentah", -20.8, 1.0, old_box, source="manual", manual_id="m1")
                ],
            ),
            SessionDetections(
                date="2027-01-02",
                session_time="17:19",
                timestamp_epoch_sec=1798881540,
                image_path="s2.jpg",
                detections=[
                    RawDetection(
                        0,
                        "Mentah",
                        -35.8,
                        1.0,
                        moved_far_box,
                        source="manual",
                        manual_id="m2",
                        pinned_track_id="CHILI-001",
                    )
                ],
            ),
        ],
        target_date="2027-01-02",
        config=cfg,
        generated_at_epoch_sec=1798881600,
    )

    assert rep.total_tracks == 1
    assert rep.tracks[0].track_id == "CHILI-001"
    assert rep.tracks[0].observation_count == 2
    assert rep.tracks[0].observations[1].bbox == moved_far_box


def test_grabcut_collapse_fallback_keeps_thin_green_chili_on_green_leaf_as_mentah():
    cfg = AnalyzerConfig()
    # Cabai hijau tipis di tengah latar daun hijau + sedikit ujung kecokelatan di atas (skenario CHILI-007)
    img = np.full((200, 200, 3), (38, 128, 42), dtype=np.uint8)
    cv2.rectangle(img, (92, 60), (108, 140), (32, 118, 36), -1)
    cv2.rectangle(img, (96, 60), (104, 68), (110, 95, 115), -1)

    res = analyze_chili_color(img, BoundingBox(0.46, 0.30, 0.54, 0.70), cfg)
    assert res.foreground_pixels >= 100
    assert res.is_anomaly is False
    assert res.stage == "Mentah"
    assert res.maturity_index < 0.0
