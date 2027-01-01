from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from chili_analyzer.cloud_worker import (
    check_supabase_connection,
    run_cloud_pipeline,
    sync_manual_boxes_supabase,
)
from chili_analyzer.color_analysis import (
    apply_detection_overrides,
    enrich_detections_with_grabcut,
    render_grabcut_overlay,
)
from chili_analyzer.config import AnalyzerConfig, PotZone
from chili_analyzer.inference import RtDetrEngine, onnxruntime_available
from chili_analyzer.spatiotemporal import (
    BoundingBox,
    RawDetection,
    SessionDetections,
    build_spatiotemporal_report,
)

WITA_TZ = timezone(timedelta(hours=8))
_PHOTO_FILENAME_RE = re.compile(r"^(?:auto_)?(?:(\d{8})_)?(\d{6})_foto\.jpg$")


@dataclass
class CapturedFrame:
    date: str
    session_time: str
    timestamp_epoch_sec: int
    path: Path
    relative_path: str


def resolve_model_path(config_path: Path | None, raw_model_path: str) -> Path:
    candidate = Path(raw_model_path)
    if candidate.is_absolute():
        return candidate
    if config_path is not None:
        return config_path.parent / candidate
    return candidate


def is_valid_date(date_str: str) -> bool:
    if len(date_str) != 10 or date_str[4] != "-" or date_str[7] != "-":
        return False
    return (
        date_str[:4].isdigit()
        and date_str[5:7].isdigit()
        and date_str[8:10].isdigit()
    )


def parse_wita_epoch(date_str: str, hhmmss: str) -> int | None:
    if not is_valid_date(date_str) or len(hhmmss) != 6 or not hhmmss.isdigit():
        return None
    try:
        dt = datetime(
            int(date_str[0:4]),
            int(date_str[5:7]),
            int(date_str[8:10]),
            int(hhmmss[0:2]),
            int(hhmmss[2:4]),
            int(hhmmss[4:6]),
            tzinfo=WITA_TZ,
        )
    except ValueError:
        return None
    return int(dt.timestamp())


def scan_captured_frames(captures_dir: Path, target_date: str) -> list[CapturedFrame]:
    if not captures_dir.exists():
        return []

    frames: list[CapturedFrame] = []
    for day_entry in captures_dir.iterdir():
        if not day_entry.is_dir():
            continue
        date_str = day_entry.name
        if not is_valid_date(date_str) or date_str > target_date:
            continue

        for file_entry in day_entry.iterdir():
            if not file_entry.is_file():
                continue
            file_name = file_entry.name
            match = _PHOTO_FILENAME_RE.match(file_name)
            if not match:
                continue
            hhmmss = match.group(2)
            epoch_sec = parse_wita_epoch(date_str, hhmmss)
            if epoch_sec is None:
                continue
            session_time = f"{hhmmss[0:2]}:{hhmmss[2:4]}"
            frames.append(
                CapturedFrame(
                    date=date_str,
                    session_time=session_time,
                    timestamp_epoch_sec=epoch_sec,
                    path=file_entry,
                    relative_path=f"{date_str}/{file_name}",
                )
            )

    frames.sort(key=lambda f: (f.timestamp_epoch_sec, f.relative_path))
    return frames


def _cmd_status(config_path: Path | None, config: AnalyzerConfig) -> int:
    model_path = resolve_model_path(config_path, config.model_path)
    out = {
        "ok": True,
        "runtime": "python",
        "pythonVersion": sys.version.split()[0],
        "onnxRuntimeAvailable": onnxruntime_available(),
        "modelPath": str(model_path),
        "modelExists": model_path.exists(),
        "threads": config.effective_threads(),
        "classes": len(config.classes),
    }
    print(json.dumps(out, indent=2))
    return 0


def load_local_manual_boxes(manual_boxes_path: Path | None) -> list[dict]:
    if manual_boxes_path is None or not manual_boxes_path.exists():
        return []
    try:
        parsed = json.loads(manual_boxes_path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def load_local_session_pot_zones(
    session_pot_zones_path: Path | None,
) -> dict[tuple[str, str], list[PotZone]]:
    if session_pot_zones_path is None or not session_pot_zones_path.exists():
        return {}
    try:
        parsed = json.loads(session_pot_zones_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(parsed, dict):
        return {}

    result: dict[tuple[str, str], list[PotZone]] = {}
    for raw_key, raw_zones in parsed.items():
        if not isinstance(raw_key, str) or "|" not in raw_key or not isinstance(raw_zones, list):
            continue
        date_part, time_part = raw_key.split("|", 1)
        zones: list[PotZone] = []
        for item in raw_zones:
            if not isinstance(item, dict):
                continue
            try:
                zones.append(PotZone.from_dict(item))
            except (KeyError, TypeError, ValueError):
                continue
        if zones:
            zones.sort(key=lambda z: z.x_min)
            result[(date_part.strip(), time_part.strip())] = zones
    return result


def load_local_detection_overrides(overrides_path: Path | None) -> list[dict]:
    if overrides_path is None or not overrides_path.exists():
        return []
    try:
        parsed = json.loads(overrides_path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _match_overrides_for_frame(
    frame: CapturedFrame,
    overrides: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Mengembalikan (auto_delete_overrides_carried_forward, exact_session_overrides)."""
    auto_deletes: list[dict] = []
    exact_session: list[dict] = []
    for entry in overrides:
        if not isinstance(entry, dict):
            continue
        e_date = str(entry.get("date") or "")
        e_time = str(entry.get("sessionTime") or "").strip()
        action = str(entry.get("action") or "").strip().lower()
        if not e_date:
            continue
        if e_date == frame.date and (not e_time or e_time == frame.session_time):
            exact_session.append(entry)
        if action == "delete" and (e_date, e_time) <= (frame.date, frame.session_time):
            auto_deletes.append(entry)
    return auto_deletes, exact_session


def _match_manual_entries_for_frame(
    frame: CapturedFrame,
    manual_entries: list[dict],
    auto_dets: list[RawDetection] | None = None,
) -> list[RawDetection]:
    current_matched: list[RawDetection] = []
    earlier_entries: list[tuple[tuple[str, str], RawDetection]] = []
    for entry in manual_entries:
        if not isinstance(entry, dict):
            continue
        bbox_raw = entry.get("bbox")
        if not isinstance(bbox_raw, dict):
            continue
        try:
            x1 = max(0.0, min(1.0, float(bbox_raw["x1"])))
            y1 = max(0.0, min(1.0, float(bbox_raw["y1"])))
            x2 = max(0.0, min(1.0, float(bbox_raw["x2"])))
            y2 = max(0.0, min(1.0, float(bbox_raw["y2"])))
            if x2 <= x1 or y2 <= y1:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        det = RawDetection(
            class_id=0,
            class_name="cabai",
            maturity_index=0.0,
            confidence=1.0,
            bbox=BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2),
            source="manual",
            manual_id=str(entry.get("id") or ""),
        )
        entry_img = str(entry.get("imagePath") or "").strip().lstrip("/")
        e_date = str(entry.get("date") or "")
        e_time = str(entry.get("sessionTime") or "")
        is_exact = (entry_img == frame.relative_path) if entry_img else (
            e_date == frame.date and e_time == frame.session_time
        )
        if is_exact:
            current_matched.append(det)
        elif e_date and (e_date, e_time) < (frame.date, frame.session_time):
            earlier_entries.append(((e_date, e_time), det))

    selected: list[RawDetection] = list(current_matched)
    earlier_entries.sort(key=lambda item: item[0], reverse=True)
    existing_auto = auto_dets or []
    for _, det in earlier_entries:
        if any(det.bbox.iou(a.bbox) >= 0.30 for a in existing_auto):
            continue
        if any(det.bbox.iou(prev.bbox) >= 0.40 for prev in selected):
            continue
        selected.append(det)
    return selected


def _render_local_overlay(
    frame: CapturedFrame,
    detections: list[RawDetection],
    config: AnalyzerConfig,
    output_dir: Path,
) -> str | None:
    if not detections:
        return None
    overlays_dir = output_dir / "overlays"
    overlays_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = frame.relative_path.replace("/", "_").rsplit(".", 1)[0]
    overlay_name = f"{safe_stem}_segmented.jpg"
    overlay_path = overlays_dir / overlay_name
    render_grabcut_overlay(
        image_path=frame.path,
        detections=detections,
        config=config,
        output_path=overlay_path,
    )
    return f"/results/overlays/{overlay_name}"


def _cmd_analyze(
    config_path: Path | None,
    config: AnalyzerConfig,
    captures_dir: Path,
    output_dir: Path,
    target_date: str,
    manual_boxes_path: Path | None = None,
    session_pot_zones_path: Path | None = None,
) -> int:
    threads = config.effective_threads()
    model_path = resolve_model_path(config_path, config.model_path)

    if not model_path.exists():
        out = {
            "status": "model_missing",
            "message": (
                f"File model RT-DETR ONNX belum ditemukan di {model_path}. "
                "Ekspor model RT-DETR ke .onnx terlebih dahulu."
            ),
            "outputFile": None,
            "threadsUsed": threads,
            "sessionsProcessed": 0,
            "totalTracks": 0,
        }
        print(json.dumps(out))
        return 2

    try:
        frames = scan_captured_frames(captures_dir, target_date)
    except OSError as exc:
        print(f"Gagal membaca direktori {captures_dir}: {exc}", file=sys.stderr)
        return 1

    if not frames:
        out = {
            "status": "no_captures",
            "message": f"Belum ada file *_foto.jpg di {captures_dir} sampai tanggal {target_date}.",
            "outputFile": None,
            "threadsUsed": threads,
            "sessionsProcessed": 0,
            "totalTracks": 0,
        }
        print(json.dumps(out))
        return 0

    try:
        engine = RtDetrEngine(model_path, config)
        predictions = engine.predict_batch([f.path for f in frames])
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    manual_entries = load_local_manual_boxes(manual_boxes_path)
    resolved_spz_path = session_pot_zones_path or (output_dir / "session_pot_zones.json")
    session_pot_zones = load_local_session_pot_zones(resolved_spz_path)
    override_entries = load_local_detection_overrides(output_dir / "detection_overrides.json")
    sessions: list[SessionDetections] = []
    for frame, auto_dets in zip(frames, predictions, strict=True):
        override_zones = session_pot_zones.get((frame.date, frame.session_time))
        frame_cfg = config.with_pot_zones(override_zones) if override_zones else config
        effective_auto = (
            enrich_detections_with_grabcut(frame.path, auto_dets, frame_cfg)
            if override_zones and auto_dets and frame.path.exists()
            else auto_dets
        )
        auto_deletes, frame_overrides = _match_overrides_for_frame(frame, override_entries)
        effective_auto = apply_detection_overrides(effective_auto, auto_deletes, frame_cfg)
        manual_raw = _match_manual_entries_for_frame(frame, manual_entries, effective_auto)
        manual_enriched = (
            enrich_detections_with_grabcut(frame.path, manual_raw, frame_cfg)
            if manual_raw
            else []
        )
        merged = apply_detection_overrides(
            [*effective_auto, *manual_enriched], frame_overrides, frame_cfg
        )
        seg_url = (
            _render_local_overlay(frame, merged, frame_cfg, output_dir)
            if frame.date == target_date and merged
            else None
        )
        sessions.append(
            SessionDetections(
                date=frame.date,
                session_time=frame.session_time,
                timestamp_epoch_sec=frame.timestamp_epoch_sec,
                image_path=frame.relative_path,
                detections=merged,
                segmented_image_url=seg_url,
            )
        )

    report = build_spatiotemporal_report(
        sessions=sessions,
        target_date=target_date,
        config=config,
        generated_at_epoch_sec=int(time.time()),
    )

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file = output_dir / f"{target_date}.json"
        out_file.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"Gagal menulis file hasil ke {output_dir}: {exc}", file=sys.stderr)
        return 1

    summary = {
        "status": "ok",
        "message": f"Analisis selesai untuk tanggal {target_date}.",
        "outputFile": str(out_file),
        "threadsUsed": threads,
        "sessionsProcessed": report.total_sessions_processed,
        "totalTracks": report.total_tracks,
    }
    print(json.dumps(summary))
    return 0


def _cmd_recompute_local(
    config: AnalyzerConfig,
    captures_dir: Path,
    output_dir: Path,
    target_date: str,
    manual_boxes_path: Path | None,
    session_pot_zones_path: Path | None = None,
) -> int:
    """Menghitung ulang GrabCut + CIE L*a*b* + tracking spasio-temporal lokal untuk kotak manual
    (menggabungkan deteksi RT-DETR yang sudah ada jika tersedia, tanpa mewajibkan model .onnx)."""
    try:
        frames = scan_captured_frames(captures_dir, target_date)
    except OSError as exc:
        print(f"Gagal membaca direktori {captures_dir}: {exc}", file=sys.stderr)
        return 1

    if not frames:
        print(
            json.dumps(
                {
                    "status": "no_captures",
                    "message": f"Belum ada file *_foto.jpg di {captures_dir} sampai tanggal {target_date}.",
                }
            )
        )
        return 0

    existing_by_path: dict[str, SessionDetections] = {}
    out_file = output_dir / f"{target_date}.json"
    if out_file.exists():
        try:
            prev_raw = json.loads(out_file.read_text(encoding="utf-8"))
            for s in prev_raw.get("sessions", []):
                parsed_s = SessionDetections.from_dict(s)
                existing_by_path[parsed_s.image_path] = parsed_s
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            pass

    manual_entries = load_local_manual_boxes(manual_boxes_path)
    resolved_spz_path = session_pot_zones_path or (output_dir / "session_pot_zones.json")
    session_pot_zones = load_local_session_pot_zones(resolved_spz_path)
    override_entries = load_local_detection_overrides(output_dir / "detection_overrides.json")
    sessions: list[SessionDetections] = []
    manual_total = 0

    for frame in frames:
        override_zones = session_pot_zones.get((frame.date, frame.session_time))
        frame_cfg = config.with_pot_zones(override_zones) if override_zones else config
        prev = existing_by_path.get(frame.relative_path)
        prev_auto_dets = [d for d in (prev.detections if prev else []) if d.source != "manual"]
        auto_deletes, frame_overrides = _match_overrides_for_frame(frame, override_entries)
        prev_auto_dets = apply_detection_overrides(prev_auto_dets, auto_deletes, frame_cfg)
        manual_raw = _match_manual_entries_for_frame(frame, manual_entries, prev_auto_dets)
        # Hitung ulang GrabCut + normalisasi varietas pot pada sesi tanggal target
        # agar perubahan varietas/batas Pot A/B/C per sesi (Bara / Pelita / Juwita) langsung berlaku ke semua buah
        if frame.date == target_date and prev_auto_dets and frame.path.exists():
            auto_dets = enrich_detections_with_grabcut(frame.path, prev_auto_dets, frame_cfg)
        else:
            auto_dets = prev_auto_dets
        manual_enriched = (
            enrich_detections_with_grabcut(frame.path, manual_raw, frame_cfg)
            if manual_raw
            else []
        )
        manual_total += len(manual_enriched)
        merged = apply_detection_overrides(
            [*auto_dets, *manual_enriched], frame_overrides, frame_cfg
        )

        # Hanya masukkan frame yang memang sudah punya deteksi (auto/manual) atau berasal dari target_date
        if not merged and frame.date != target_date and prev is None:
            continue

        seg_url = (
            _render_local_overlay(frame, merged, frame_cfg, output_dir)
            if frame.date == target_date and merged
            else (prev.segmented_image_url if prev else None)
        )
        sessions.append(
            SessionDetections(
                date=frame.date,
                session_time=frame.session_time,
                timestamp_epoch_sec=frame.timestamp_epoch_sec,
                image_path=frame.relative_path,
                detections=merged,
                segmented_image_url=seg_url,
            )
        )

    report = build_spatiotemporal_report(
        sessions=sessions,
        target_date=target_date,
        config=config,
        generated_at_epoch_sec=int(time.time()),
    )

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        out_file.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"Gagal menulis file hasil ke {output_dir}: {exc}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {
                "status": "ok",
                "outputFile": str(out_file),
                "manualDetections": manual_total,
                "sessionsProcessed": report.total_sessions_processed,
                "totalTracks": report.total_tracks,
            }
        )
    )
    return 0


def _cmd_track_json(
    config: AnalyzerConfig,
    input_path: Path,
    output_path: Path,
    target_date: str,
) -> int:
    try:
        raw = input_path.read_text(encoding="utf-8")
        raw_sessions = json.loads(raw)
        sessions = [SessionDetections.from_dict(item) for item in raw_sessions]
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        print(f"Gagal memproses input JSON {input_path}: {exc}", file=sys.stderr)
        return 1

    report = build_spatiotemporal_report(
        sessions=sessions,
        target_date=target_date,
        config=config,
        generated_at_epoch_sec=int(time.time()),
    )

    try:
        if output_path.parent:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"Gagal menulis {output_path}: {exc}", file=sys.stderr)
        return 1

    print(str(output_path))
    return 0


def build_parser() -> argparse.ArgumentParser:
    config_parent = argparse.ArgumentParser(add_help=False)
    config_parent.add_argument(
        "--config",
        type=Path,
        default=argparse.SUPPRESS,
        help="Path file konfigurasi JSON",
    )

    parser = argparse.ArgumentParser(
        prog="chili-analyzer",
        description="Worker Python (RT-DETR ONNX + Spatio-Temporal) untuk analisis dan estimasi laju kematangan cabai",
    )
    parser.add_argument("--config", type=Path, default=None, help="Path file konfigurasi JSON")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "status",
        parents=[config_parent],
        help="Periksa status konfigurasi, onnxruntime, model .onnx, dan CPU",
    )

    analyze_p = sub.add_parser(
        "analyze",
        parents=[config_parent],
        help="Jalankan inferensi RT-DETR + analisis spasio-temporal",
    )
    analyze_p.add_argument("--captures-dir", type=Path, required=True)
    analyze_p.add_argument("--output-dir", type=Path, required=True)
    analyze_p.add_argument("--date", type=str, required=True)
    analyze_p.add_argument("--manual-boxes", type=Path, default=None)
    analyze_p.add_argument("--session-pot-zones", type=Path, default=None)

    recompute_p = sub.add_parser(
        "recompute-local",
        parents=[config_parent],
        help="Hitung ulang GrabCut + CIE L*a*b* + tracking spasio-temporal lokal dengan kotak manual",
    )
    recompute_p.add_argument("--captures-dir", type=Path, required=True)
    recompute_p.add_argument("--output-dir", type=Path, required=True)
    recompute_p.add_argument("--date", type=str, required=True)
    recompute_p.add_argument("--manual-boxes", type=Path, default=None)
    recompute_p.add_argument("--session-pot-zones", type=Path, default=None)

    sync_manual_p = sub.add_parser(
        "sync-manual",
        parents=[config_parent],
        help="Sinkronkan & hitung ulang GrabCut untuk kotak manual dan edit varietas pot di Supabase",
    )
    sync_manual_p.add_argument("--date", type=str, default=None, help="Tanggal WITA YYYY-MM-DD")
    sync_manual_p.add_argument(
        "--all-dates",
        action="store_true",
        help="Hitung ulang seluruh tanggal secara kronologis (mis. setelah mengganti varietas pot di pertengahan)",
    )

    track_p = sub.add_parser(
        "track-json",
        parents=[config_parent],
        help="Uji perhitungan spasio-temporal dari file JSON deteksi",
    )
    track_p.add_argument("--input", type=Path, required=True)
    track_p.add_argument("--output", type=Path, required=True)
    track_p.add_argument("--date", type=str, required=True)

    sub.add_parser(
        "check-supabase",
        parents=[config_parent],
        help="Verifikasi koneksi GitHub Actions / lokal ke tabel & Storage Supabase",
    )

    cloud_p = sub.add_parser(
        "cloud-run",
        parents=[config_parent],
        help="Capture RTSP (atau gambar lokal), inferensi RT-DETR ONNX, dan simpan ke Supabase",
    )
    cloud_p.add_argument("--rtsp-url", type=str, default=None, help="Override RTSP_URL dari env")
    cloud_p.add_argument("--image", type=Path, default=None, help="Pakai file foto lokal untuk uji coba tanpa RTSP")
    cloud_p.add_argument("--duration", type=int, default=30, help="Durasi cuplikan RTSP dalam detik (default: 30)")
    cloud_p.add_argument("--source", type=str, default="scheduled", help="Sumber eksekusi: scheduled atau manual")
    cloud_p.add_argument("--date", type=str, default=None, help="Override tanggal WITA YYYY-MM-DD")
    cloud_p.add_argument("--session-time", type=str, default=None, help="Override jam sesi HH:MM WITA")
    cloud_p.add_argument(
        "--debug-dir",
        type=Path,
        default=None,
        help="Simpan visualisasi 3-panel GrabCut tiap buah ke direktori lokal",
    )

    debug_p = sub.add_parser(
        "debug-grabcut",
        parents=[config_parent],
        help="Uji & simpan visualisasi GrabCut + CIE L*a*b* pada 1 foto lokal tanpa perlu model ONNX",
    )
    debug_p.add_argument("--image", type=Path, required=True, help="Path foto cabai lokal")
    debug_p.add_argument(
        "--bbox",
        type=str,
        action="append",
        required=True,
        help="Koordinat ternormalisasi x1,y1,x2,y2 (boleh diulang untuk >1 buah)",
    )
    debug_p.add_argument(
        "--out-dir",
        type=Path,
        default=Path("debug_grabcut"),
        help="Folder keluaran gambar visualisasi (default: debug_grabcut)",
    )

    return parser


def _cmd_check_supabase() -> int:
    try:
        result = check_supabase_connection()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def _cmd_cloud_run(config_path: Path | None, config: AnalyzerConfig, args: argparse.Namespace) -> int:
    model_path = resolve_model_path(config_path, config.model_path)
    try:
        result = run_cloud_pipeline(
            config=config,
            model_path=model_path,
            rtsp_url=args.rtsp_url,
            image_path=args.image,
            duration_sec=args.duration,
            source=args.source,
            target_date=args.date,
            session_time=args.session_time,
            debug_dir=args.debug_dir,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def _cmd_debug_grabcut(config: AnalyzerConfig, args: argparse.Namespace) -> int:
    image_path: Path = args.image
    out_dir: Path = args.out_dir
    if not image_path.exists():
        print(f"File gambar tidak ditemukan: {image_path}", file=sys.stderr)
        return 1

    raw_dets: list[RawDetection] = []
    for raw_box in args.bbox:
        parts = [p.strip() for p in raw_box.split(",")]
        if len(parts) != 4:
            print(f"Format --bbox harus x1,y1,x2,y2 (dapat: {raw_box})", file=sys.stderr)
            return 1
        x1, y1, x2, y2 = (float(p) for p in parts)
        raw_dets.append(
            RawDetection(
                class_id=0,
                class_name="cabai",
                maturity_index=0.0,
                confidence=1.0,
                bbox=BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2),
            )
        )

    enriched = enrich_detections_with_grabcut(image_path, raw_dets, config, debug_dir=out_dir)
    overlay_path = render_grabcut_overlay(
        image_path=image_path,
        detections=enriched,
        config=config,
        output_path=out_dir / "overlay_grabcut.jpg",
    )
    print(
        json.dumps(
            {
                "ok": True,
                "overlayImage": str(overlay_path),
                "debugDir": str(out_dir),
                "results": [d.to_dict() for d in enriched],
            },
            indent=2,
        )
    )
    return 0


def _cmd_sync_manual(
    config: AnalyzerConfig,
    target_date: str | None,
    all_dates: bool = False,
) -> int:
    try:
        result = sync_manual_boxes_supabase(
            config=config,
            target_date=target_date,
            all_dates=all_dates,
        )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = AnalyzerConfig.load_or_default(args.config)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.command == "status":
        return _cmd_status(args.config, config)
    if args.command == "analyze":
        return _cmd_analyze(
            args.config,
            config,
            args.captures_dir,
            args.output_dir,
            args.date,
            args.manual_boxes,
            args.session_pot_zones,
        )
    if args.command == "recompute-local":
        return _cmd_recompute_local(
            config,
            args.captures_dir,
            args.output_dir,
            args.date,
            args.manual_boxes,
            args.session_pot_zones,
        )
    if args.command == "track-json":
        return _cmd_track_json(config, args.input, args.output, args.date)
    if args.command == "check-supabase":
        return _cmd_check_supabase()
    if args.command == "cloud-run":
        return _cmd_cloud_run(args.config, config, args)
    if args.command == "sync-manual":
        return _cmd_sync_manual(config, args.date, args.all_dates)
    if args.command == "debug-grabcut":
        return _cmd_debug_grabcut(config, args)
    return 1
