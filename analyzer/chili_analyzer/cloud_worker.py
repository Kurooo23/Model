from __future__ import annotations

import os
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from chili_analyzer.color_analysis import (
    apply_detection_overrides,
    enrich_detections_with_grabcut,
    render_grabcut_overlay,
)
from chili_analyzer.config import AnalyzerConfig, PotZone
from chili_analyzer.inference import RtDetrEngine
from chili_analyzer.spatiotemporal import (
    BoundingBox,
    RawDetection,
    SessionDetections,
    build_spatiotemporal_report,
)

WITA_TZ = timezone(timedelta(hours=8))
STORAGE_BUCKET = "captures"


def _import_cv2():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError(
            "Paket 'opencv-python-headless' belum terpasang. Jalankan `pip install -r requirements.txt` di folder analyzer."
        ) from exc
    return cv2


def _import_supabase():
    try:
        from supabase import create_client
    except ImportError as exc:
        raise RuntimeError(
            "Paket 'supabase' belum terpasang. Jalankan `pip install -r requirements.txt` di folder analyzer."
        ) from exc
    return create_client


def get_supabase_credentials(
    url: str | None = None,
    key: str | None = None,
) -> tuple[str, str]:
    resolved_url = (url or os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    resolved_key = (
        key
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_KEY")
        or ""
    ).strip()

    if not resolved_url or not resolved_key:
        raise RuntimeError(
            "SUPABASE_URL dan SUPABASE_SERVICE_ROLE_KEY wajib diisi di environment / GitHub Actions Secrets."
        )
    return resolved_url, resolved_key


def create_supabase_client(url: str | None = None, key: str | None = None):
    create_client = _import_supabase()
    resolved_url, resolved_key = get_supabase_credentials(url, key)
    return create_client(resolved_url, resolved_key)


def now_wita() -> datetime:
    return datetime.now(WITA_TZ)


def capture_best_frame_rtsp(
    rtsp_url: str,
    output_path: Path,
    duration_sec: int = 30,
    sample_interval_sec: float = 0.5,
    target_width: int = 0,
    target_height: int = 0,
) -> Path:
    """Mencuplik aliran RTSP selama duration_sec dan memilih 1 frame paling tajam (Laplacian variance).
    Default target_width/target_height = 0 (pertahankan resolusi asli kamera, mis. 4 MP 2560x1440)."""
    cv2 = _import_cv2()
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

    cap = cv2.VideoCapture(rtsp_url, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        raise RuntimeError(
            "Gagal membuka stream RTSP. Pastikan kamera aktif dan RTSP_URL/tunnel dapat diakses dari internet."
        )

    best_frame = None
    best_score = -1.0
    frames_evaluated = 0
    started = time.monotonic()
    deadline = started + max(1, duration_sec)
    next_sample = started

    try:
        while time.monotonic() < deadline:
            ok, frame = cap.read()
            if not ok or frame is None:
                if frames_evaluated > 0:
                    break
                time.sleep(0.2)
                continue

            now = time.monotonic()
            if now < next_sample and frames_evaluated > 0:
                continue
            next_sample = now + sample_interval_sec

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            frames_evaluated += 1

            if sharpness > best_score:
                best_score = sharpness
                best_frame = frame.copy()
    finally:
        cap.release()

    if best_frame is None:
        raise RuntimeError("Tidak ada frame valid yang berhasil dibaca dari stream RTSP.")

    if target_width > 0 and target_height > 0:
        fh, fw = best_frame.shape[:2]
        if fw != target_width or fh != target_height:
            interp = cv2.INTER_AREA if (fw > target_width or fh > target_height) else cv2.INTER_LINEAR
            best_frame = cv2.resize(best_frame, (target_width, target_height), interpolation=interp)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ok_write = cv2.imwrite(
        str(output_path),
        best_frame,
        [int(cv2.IMWRITE_JPEG_QUALITY), 92],
    )
    if not ok_write:
        raise RuntimeError(f"Gagal menyimpan frame terbaik ke {output_path}.")

    return output_path


def check_supabase_connection(url: str | None = None, key: str | None = None) -> dict:
    """Memverifikasi koneksi ke tabel PostgreSQL dan Storage bucket 'captures' di Supabase."""
    client = create_supabase_client(url, key)

    tables_status: dict[str, int] = {}
    for table_name in ("capture_sessions", "chili_observations", "daily_reports"):
        resp = client.table(table_name).select("*", count="exact").limit(1).execute()
        tables_status[table_name] = int(resp.count or 0)

    manual_boxes_ready = False
    try:
        mb_resp = client.table("manual_boxes").select("*", count="exact").limit(1).execute()
        tables_status["manual_boxes"] = int(mb_resp.count or 0)
        manual_boxes_ready = True
    except Exception:
        manual_boxes_ready = False

    pot_zones_ready = False
    try:
        pz_resp = client.table("pot_zones").select("*", count="exact").limit(1).execute()
        tables_status["pot_zones"] = int(pz_resp.count or 0)
        pot_zones_ready = True
    except Exception:
        pot_zones_ready = False

    session_pot_zones_ready = False
    try:
        spz_resp = client.table("session_pot_zones").select("*", count="exact").limit(1).execute()
        tables_status["session_pot_zones"] = int(spz_resp.count or 0)
        session_pot_zones_ready = True
    except Exception:
        session_pot_zones_ready = False

    detection_overrides_ready = False
    try:
        do_resp = client.table("detection_overrides").select("*", count="exact").limit(1).execute()
        tables_status["detection_overrides"] = int(do_resp.count or 0)
        detection_overrides_ready = True
    except Exception:
        detection_overrides_ready = False

    buckets = client.storage.list_buckets()
    bucket_names = [
        b.name if hasattr(b, "name") else b.get("name", "")
        for b in (buckets or [])
    ]

    return {
        "ok": True,
        "supabaseConnected": True,
        "tables": tables_status,
        "manualBoxesTableReady": manual_boxes_ready,
        "potZonesTableReady": pot_zones_ready,
        "sessionPotZonesTableReady": session_pot_zones_ready,
        "detectionOverridesTableReady": detection_overrides_ready,
        "capturesBucketReady": STORAGE_BUCKET in bucket_names,
        "bucketsFound": bucket_names,
    }


def _apply_supabase_pot_zones(client, config: AnalyzerConfig) -> AnalyzerConfig:
    """Memuat konfigurasi varietas pot (Bara / Pelita / Juwita) dari tabel pot_zones Supabase jika tersedia."""
    try:
        resp = (
            client.table("pot_zones")
            .select("id, variety, x_min, x_max, ripe_ref_index, unripe_threshold_index")
            .order("x_min")
            .execute()
        )
        rows = resp.data or []
        if not rows:
            return config
        zones = [
            PotZone.from_dict(
                {
                    "id": row["id"],
                    "variety": row["variety"],
                    "xMin": row["x_min"],
                    "xMax": row["x_max"],
                    **(
                        {"ripeRefIndex": row["ripe_ref_index"]}
                        if row.get("ripe_ref_index") is not None
                        else {}
                    ),
                    **(
                        {"unripeThresholdIndex": row["unripe_threshold_index"]}
                        if row.get("unripe_threshold_index") is not None
                        else {}
                    ),
                }
            )
            for row in rows
        ]
        config.pot_zones = zones
    except Exception:
        pass
    return config


def _load_session_pot_zones_supabase(
    client, target_date: str
) -> dict[tuple[str, str], list[PotZone]]:
    """Membaca override varietas & batas pot per sesi dari tabel session_pot_zones Supabase."""
    try:
        resp = (
            client.table("session_pot_zones")
            .select(
                "capture_date, session_time, pot_id, variety, x_min, x_max, ripe_ref_index, unripe_threshold_index"
            )
            .lte("capture_date", target_date)
            .order("x_min")
            .execute()
        )
        rows = resp.data or []
    except Exception:
        return {}

    grouped: dict[tuple[str, str], list[PotZone]] = {}
    for row in rows:
        try:
            key = (str(row["capture_date"]), str(row["session_time"]))
            zone = PotZone.from_dict(
                {
                    "id": row["pot_id"],
                    "variety": row["variety"],
                    "xMin": row["x_min"],
                    "xMax": row["x_max"],
                    **(
                        {"ripeRefIndex": row["ripe_ref_index"]}
                        if row.get("ripe_ref_index") is not None
                        else {}
                    ),
                    **(
                        {"unripeThresholdIndex": row["unripe_threshold_index"]}
                        if row.get("unripe_threshold_index") is not None
                        else {}
                    ),
                }
            )
            grouped.setdefault(key, []).append(zone)
        except (KeyError, TypeError, ValueError):
            continue

    for zones in grouped.values():
        zones.sort(key=lambda z: z.x_min)
    return grouped


def _load_detection_overrides_supabase(client, target_date: str) -> list[dict]:
    """Membaca koreksi deteksi (delete / not_anomaly / mark_anomaly) dari tabel detection_overrides."""
    try:
        resp = (
            client.table("detection_overrides")
            .select("id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, action, note")
            .lte("capture_date", target_date)
            .order("created_at")
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def _load_manual_boxes_supabase(client, target_date: str) -> list[dict]:
    """Membaca kotak cabai manual dari tabel manual_boxes Supabase (aman jika tabel belum dibuat)."""
    try:
        resp = (
            client.table("manual_boxes")
            .select("id, capture_date, session_time, bbox_x1, bbox_y1, bbox_x2, bbox_y2, note")
            .lte("capture_date", target_date)
            .order("created_at")
            .execute()
        )
        return resp.data or []
    except Exception:
        return []


def _parse_pinned_track_id(note: object) -> str | None:
    """Membaca target Track ID (mis. 'CHILI-025') dari catatan edit/reposisi kotak di web."""
    text = str(note or "").strip()
    if not text:
        return None
    low = text.lower()
    if "(reposition)" not in low and "(edited)" not in low:
        return None
    import re

    m = re.search(r"\b(CHILI-\d{3,})\b", text.upper())
    return m.group(1) if m else None


def _manual_rows_to_raw(rows: list[dict]) -> list[RawDetection]:
    dets: list[RawDetection] = []
    for row in rows:
        try:
            x1 = max(0.0, min(1.0, float(row["bbox_x1"])))
            y1 = max(0.0, min(1.0, float(row["bbox_y1"])))
            x2 = max(0.0, min(1.0, float(row["bbox_x2"])))
            y2 = max(0.0, min(1.0, float(row["bbox_y2"])))
            if x2 <= x1 or y2 <= y1:
                continue
            dets.append(
                RawDetection(
                    class_id=0,
                    class_name="cabai",
                    maturity_index=0.0,
                    confidence=1.0,
                    bbox=BoundingBox(x1=x1, y1=y1, x2=x2, y2=y2),
                    source="manual",
                    manual_id=str(row["id"]),
                    pinned_track_id=_parse_pinned_track_id(row.get("note")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return dets


def _select_auto_delete_overrides_for_session(
    all_override_rows: list[dict],
    session_date: str,
    session_time: str,
) -> list[dict]:
    """Mewariskan (carry-forward) koreksi 'delete' untuk deteksi otomatis (false positive)
    dari sesi sebelumnya ke sesi berikutnya pada kamera tetap, sehingga salah deteksi
    yang sudah dihapus di pagi/siang tidak muncul lagi di sore/besok dan tidak memutus ID tracking."""
    out: list[dict] = []
    for row in all_override_rows:
        if str(row.get("action") or "").strip().lower() != "delete":
            continue
        r_date = str(row.get("capture_date") or "")
        r_time = str(row.get("session_time") or "")
        if r_date and (r_date, r_time) <= (session_date, session_time):
            out.append(row)
    return out


def _extract_closed_override_events(
    all_override_rows: list[dict],
    all_manual_rows: list[dict] | None = None,
) -> list[tuple[str, str, BoundingBox]]:
    """Mengekstrak daftar event penutupan/penghapusan track (action='delete') beserta waktu sesinya
    agar track yang ditutup/dipetik tidak pernah dipakai ulang ID-nya oleh cabai baru.

    Pengecualian: jika pada SESI YANG SAMA pengguna juga menggambar kotak manual pengganti
    di dekat kotak yang dihapus (IoU >= 0.15 atau jarak centroid <= 0.035), itu diperlakukan
    sebagai reposisi/perbaikan posisi kotak (bukan buah dipetik), sehingga ID track lama tetap menyambung."""
    manual_by_session: dict[tuple[str, str], list[BoundingBox]] = {}
    pinned_by_session: dict[tuple[str, str], set[str]] = {}
    for mrow in all_manual_rows or []:
        m_date = str(mrow.get("capture_date") or "")
        m_time = str(mrow.get("session_time") or "")
        if not m_date:
            continue
        pin = _parse_pinned_track_id(mrow.get("note"))
        if pin:
            pinned_by_session.setdefault((m_date, m_time), set()).add(pin)
        try:
            mb = BoundingBox(
                x1=float(mrow["bbox_x1"]),
                y1=float(mrow["bbox_y1"]),
                x2=float(mrow["bbox_x2"]),
                y2=float(mrow["bbox_y2"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        manual_by_session.setdefault((m_date, m_time), []).append(mb)

    events: list[tuple[str, str, BoundingBox]] = []
    for row in all_override_rows:
        if str(row.get("action") or "").strip().lower() != "delete":
            continue
        r_date = str(row.get("capture_date") or "")
        r_time = str(row.get("session_time") or "")
        if not r_date:
            continue
        try:
            bbox = BoundingBox(
                x1=float(row["bbox_x1"]),
                y1=float(row["bbox_y1"]),
                x2=float(row["bbox_x2"]),
                y2=float(row["bbox_y2"]),
            )
        except (KeyError, TypeError, ValueError):
            continue
        # Jika ini delete hasil "Edit Posisi / Ukuran" (reposition), JANGAN tutup track-nya meskipun
        # kotak baru digeser jauh (> 0.045), selama manual_rows diberikan (mode evaluasi close_events).
        if all_manual_rows is not None:
            ov_pin = _parse_pinned_track_id(row.get("note"))
            if ov_pin and ov_pin in pinned_by_session.get((r_date, r_time), set()):
                continue
            if "(reposition)" in str(row.get("note") or "").lower():
                continue
        same_session_manuals = manual_by_session.get((r_date, r_time), [])
        is_reposition = any(
            bbox.iou(mb) >= 0.15 or bbox.centroid_distance(mb) <= 0.045
            for mb in same_session_manuals
        )
        if is_reposition:
            continue
        events.append((r_date, r_time, bbox))
    return events


def _select_manual_raw_for_session(
    all_manual_rows: list[dict],
    session_date: str,
    session_time: str,
    auto_dets: list[RawDetection],
    all_override_rows: list[dict] | None = None,
) -> list[RawDetection]:
    """Memilih kotak manual untuk suatu sesi:
    1) Kotak manual yang digambar langsung pada sesi ini, PLUS
    2) Warisan (carry-forward) kotak manual dari sesi/hari sebelumnya agar buah yang sama
       otomatis tetap terhitung & ter-track antar sesi (08:00 -> 13:00 -> 17:00)
       selama buah tersebut belum dideteksi otomatis oleh RT-DETR (IoU < 0.30),
       belum digantikan oleh kotak manual baru pada sesi ini, dan belum ditutup/dihapus.
    """
    current_rows = []
    earlier_rows = []
    # Untuk memblokir kotak warisan lama yang memang dihapus di sesi antara r_key dan sess_key,
    # pakai seluruh delete overrides (termasuk yang disertai reposisi agar kotak lama yang meleset ikut terganti)
    all_delete_events = _extract_closed_override_events(all_override_rows or [], all_manual_rows=None)
    sess_key = (session_date, session_time)

    for row in all_manual_rows:
        r_date = str(row.get("capture_date") or "")
        r_time = str(row.get("session_time") or "")
        if not r_date:
            continue
        if r_date == session_date and r_time == session_time:
            current_rows.append(row)
        elif (r_date, r_time) < sess_key:
            earlier_rows.append(row)

    selected: list[RawDetection] = []
    for det in _manual_rows_to_raw(current_rows):
        if any(det.bbox.iou(prev.bbox) >= 0.85 for prev in selected):
            continue
        selected.append(det)

    # Urutkan warisan dari yang paling baru agar koordinat terbaru menjadi prioritas
    earlier_rows.sort(
        key=lambda r: (str(r.get("capture_date") or ""), str(r.get("session_time") or "")),
        reverse=True,
    )
    for row in earlier_rows:
        r_key = (str(row.get("capture_date") or ""), str(row.get("session_time") or ""))
        converted = _manual_rows_to_raw([row])
        if not converted:
            continue
        det = converted[0]
        # Jika kotak manual lama ini sudah ditutup/dihapus di sesi antara r_key dan sess_key, jangan wariskan lagi
        # (kecuali jika delete terjadi di sesi yang SAMA dengan pembuatan kotak manual ini — itu berarti user
        # menghapus false-positive RT-DETR lalu langsung menggambar kotak manual baru di sesi tsb)
        if any(
            r_key < (ov_date, ov_time) <= sess_key and det.bbox.iou(ov_bbox) >= 0.50
            for ov_date, ov_time, ov_bbox in all_delete_events
        ):
            continue
        # Jika RT-DETR di sesi baru ini sudah mendeteksi buahnya sendiri, tidak perlu dobel
        if any(det.bbox.iou(a.bbox) >= 0.30 for a in auto_dets):
            continue
        # Jika kotak manual sesi ini sudah mereposisi buah yang sama (dekat/tumpang tindih), skip warisan lama
        if any(
            det.bbox.iou(prev.bbox) >= 0.15 or det.bbox.centroid_distance(prev.bbox) <= 0.025
            for prev in selected
        ):
            continue
        selected.append(det)

    return selected


def _dedupe_auto_against_manual(
    auto_dets: list[RawDetection],
    manual_raw: list[RawDetection],
) -> list[RawDetection]:
    """Membuang kotak manual yang pernah ter-load sebagai 'auto' dari chili_observations
    (IoU >= 0.85 terhadap manual_boxes) serta mencegah duplikat kotak identik (IoU >= 0.92)."""
    cleaned: list[RawDetection] = []
    for det in auto_dets:
        if any(det.bbox.iou(m.bbox) >= 0.85 for m in manual_raw):
            continue
        if any(det.bbox.iou(prev.bbox) >= 0.92 for prev in cleaned):
            continue
        cleaned.append(det)
    return cleaned


def _load_existing_report_sessions(
    client,
    target_date: str,
) -> dict[tuple[str, str], SessionDetections]:
    """Memuat sesi historis terbaru dari daily_reports (<= target_date) agar metadata
    potId, variety, source, manualId, dan segmentedImageUrl terjaga lintas hari."""
    sessions_map: dict[tuple[str, str], SessionDetections] = {}
    try:
        rep_resp = (
            client.table("daily_reports")
            .select("target_date, report_json")
            .lte("target_date", target_date)
            .order("target_date", desc=True)
            .limit(1)
            .execute()
        )
        if rep_resp.data:
            raw_rep = rep_resp.data[0].get("report_json") or {}
            for s in raw_rep.get("sessions", []):
                parsed_s = SessionDetections.from_dict(s)
                sessions_map[(parsed_s.date, parsed_s.session_time)] = parsed_s
    except Exception:
        pass
    return sessions_map


def _match_track_ids_for_session(
    report,
    session_date: str,
    session_time: str,
    detections: list[RawDetection],
) -> list[str]:
    """Memetakan setiap RawDetection pada sesi tertentu ke Track ID terkunci (CHILI-xxx) dari report."""
    session_obs: list[tuple[str, BoundingBox]] = []
    for track in report.tracks:
        for obs in track.observations:
            if obs.date == session_date and obs.session_time == session_time:
                session_obs.append((track.track_id, obs.bbox))

    mapped: list[str] = []
    used: set[int] = set()
    for idx, det in enumerate(detections, start=1):
        best_i = -1
        best_iou = -1.0
        for oi, (_, obbox) in enumerate(session_obs):
            if oi in used:
                continue
            iou = det.bbox.iou(obbox)
            if iou > best_iou:
                best_iou = iou
                best_i = oi
        if best_i >= 0 and best_iou >= 0.50:
            used.add(best_i)
            mapped.append(session_obs[best_i][0])
        else:
            mapped.append(f"CHILI-{idx:03d}")
    return mapped


def _load_historical_sessions(
    client,
    target_date: str,
) -> list[SessionDetections]:
    sessions_resp = (
        client.table("capture_sessions")
        .select("id, capture_date, session_time, captured_at, image_url")
        .lte("capture_date", target_date)
        .order("captured_at")
        .execute()
    )
    session_rows = sessions_resp.data or []
    if not session_rows:
        return []

    obs_resp = (
        client.table("chili_observations")
        .select(
            "session_id, class_id, stage, maturity_index, confidence, bbox_x1, bbox_y1, bbox_x2, bbox_y2, is_anomaly, l_avg, a_avg, b_avg"
        )
        .lte("capture_date", target_date)
        .execute()
    )
    obs_by_session: dict[str, list[RawDetection]] = {}
    for row in obs_resp.data or []:
        sid = str(row["session_id"])
        raw_im = row.get("maturity_index")
        raw_l = row.get("l_avg")
        raw_a = row.get("a_avg")
        raw_b = row.get("b_avg")
        obs_by_session.setdefault(sid, []).append(
            RawDetection(
                class_id=int(row["class_id"]),
                class_name=str(row["stage"]),
                maturity_index=float(raw_im) if raw_im is not None else 0.0,
                confidence=float(row["confidence"]),
                bbox=BoundingBox(
                    x1=float(row["bbox_x1"]),
                    y1=float(row["bbox_y1"]),
                    x2=float(row["bbox_x2"]),
                    y2=float(row["bbox_y2"]),
                ),
                is_anomaly=bool(row.get("is_anomaly", False)),
                l_star_avg=float(raw_l) if raw_l is not None else None,
                a_star_avg=float(raw_a) if raw_a is not None else None,
                b_star_avg=float(raw_b) if raw_b is not None else None,
            )
        )

    historical: list[SessionDetections] = []
    for row in session_rows:
        sid = str(row["id"])
        captured_at_raw = str(row["captured_at"]).replace("Z", "+00:00")
        try:
            epoch_sec = int(datetime.fromisoformat(captured_at_raw).timestamp())
        except ValueError:
            epoch_sec = int(time.time())

        historical.append(
            SessionDetections(
                date=str(row["capture_date"]),
                session_time=str(row["session_time"]),
                timestamp_epoch_sec=epoch_sec,
                image_path=str(row["image_url"]),
                detections=obs_by_session.get(sid, []),
            )
        )
    return historical


def _upload_capture_image(client, local_image: Path, storage_path: str) -> str:
    payload = local_image.read_bytes()
    client.storage.from_(STORAGE_BUCKET).upload(
        path=storage_path,
        file=payload,
        file_options={"content-type": "image/jpeg", "upsert": "true"},
    )
    public_url = client.storage.from_(STORAGE_BUCKET).get_public_url(storage_path)
    return str(public_url)


def _try_import_psutil():
    try:
        import psutil
    except ImportError:
        return None
    return psutil


def _wita_slot_name(hhmm: str) -> str | None:
    """Memetakan jam WITA (HH:MM) ke jendela resmi Proposal TA:
    pagi (08:00-09:59), siang (13:00-14:59), sore (17:00-18:59).
    Mengembalikan None jika di luar jendela resmi (mis. cron pagi yang telat sampai 12:43 atau malam hari)."""
    try:
        hour = int(str(hhmm).split(":", 1)[0])
    except (ValueError, IndexError):
        return None
    if 8 <= hour <= 9:
        return "pagi"
    if 13 <= hour <= 14:
        return "siang"
    if 17 <= hour <= 18:
        return "sore"
    return None


def _should_skip_scheduled_run(client, resolved_date: str, resolved_session_time: str) -> str | None:
    """Mencegah cron GitHub Actions yang telat merekam di luar jam sesi resmi atau mendobel slot yang sudah ada."""
    slot = _wita_slot_name(resolved_session_time)
    if slot is None:
        return (
            f"Dilewati: cron telat masuk pada pukul {resolved_session_time} WITA "
            "(di luar jendela resmi 08:00-09:59, 13:00-14:59, 17:00-18:59 WITA)."
        )
    try:
        resp = (
            client.table("capture_sessions")
            .select("session_time, source")
            .eq("capture_date", resolved_date)
            .execute()
        )
        for row in resp.data or []:
            existing_time = str(row.get("session_time") or "")
            if _wita_slot_name(existing_time) == slot:
                return (
                    f"Dilewati: slot {slot} tanggal {resolved_date} sudah terisi sesi "
                    f"{existing_time} ({row.get('source') or 'unknown'})."
                )
    except Exception:
        pass
    return None


def run_cloud_pipeline(
    config: AnalyzerConfig,
    model_path: Path,
    rtsp_url: str | None = None,
    image_path: Path | None = None,
    duration_sec: int = 30,
    source: str = "scheduled",
    target_date: str | None = None,
    session_time: str | None = None,
    debug_dir: Path | None = None,
) -> dict:
    """Alur lengkap GitHub Actions Runner: Capture RTSP -> Inferensi RT-DETR ONNX -> Simpan ke Supabase."""
    if not model_path.exists():
        raise RuntimeError(
            f"Model RT-DETR ONNX belum ditemukan di {model_path}. "
            "Upload model ke GitHub Releases (file best.onnx) atau letakkan di analyzer/models/."
        )

    e2e_started = time.perf_counter()
    psutil = _try_import_psutil()
    proc = psutil.Process(os.getpid()) if psutil is not None else None

    client = create_supabase_client()
    config = _apply_supabase_pot_zones(client, config)
    now = now_wita()
    resolved_date = target_date or now.strftime("%Y-%m-%d")
    resolved_session_time = session_time or now.strftime("%H:%M")

    if source == "scheduled" and image_path is None:
        skip_reason = _should_skip_scheduled_run(client, resolved_date, resolved_session_time)
        if skip_reason:
            return {
                "ok": True,
                "status": "skipped",
                "date": resolved_date,
                "sessionTime": resolved_session_time,
                "reason": skip_reason,
            }
    session_pot_zones = _load_session_pot_zones_supabase(client, resolved_date)
    if (resolved_date, resolved_session_time) in session_pot_zones:
        config = config.with_pot_zones(session_pot_zones[(resolved_date, resolved_session_time)])
    stamp_ddmmyyyy = (
        f"{resolved_date[8:10]}{resolved_date[5:7]}{resolved_date[0:4]}"
        if len(resolved_date) == 10
        else now.strftime("%d%m%Y")
    )
    stamp_hhmmss = now.strftime("%H%M%S")
    auto_prefix = "auto_" if source == "scheduled" else ""
    photo_stamp = f"{auto_prefix}{stamp_ddmmyyyy}_{stamp_hhmmss}"
    epoch_sec = int(now.timestamp())

    with tempfile.TemporaryDirectory(prefix="chili_runner_") as tmp_dir:
        if image_path is not None:
            if not image_path.exists():
                raise RuntimeError(f"File gambar uji tidak ditemukan: {image_path}")
            frame_path = image_path
        else:
            resolved_rtsp = (rtsp_url or os.getenv("RTSP_URL") or "").strip()
            if not resolved_rtsp:
                raise RuntimeError(
                    "RTSP_URL belum diatur di GitHub Actions Secrets (atau gunakan --image untuk pengujian lokal)."
                )
            frame_path = Path(tmp_dir) / f"{photo_stamp}_foto.jpg"
            capture_best_frame_rtsp(
                rtsp_url=resolved_rtsp,
                output_path=frame_path,
                duration_sec=duration_sec,
                target_width=config.capture_width,
                target_height=config.capture_height,
            )

        engine = RtDetrEngine(model_path, config)
        if psutil is not None:
            psutil.cpu_percent(interval=None)
        t0 = time.perf_counter()
        auto_detections = engine.predict(frame_path)
        elapsed_sec = max(time.perf_counter() - t0, 1e-6)

        all_override_rows = _load_detection_overrides_supabase(client, resolved_date)
        auto_delete_overrides = _select_auto_delete_overrides_for_session(
            all_override_rows, resolved_date, resolved_session_time
        )
        # Hapus dulu false-positive RT-DETR yang pernah dihapus di sesi sebelumnya
        # sebelum memilih kotak manual warisan agar tidak memblokir kotak manual atau bikin ID baru
        auto_detections = apply_detection_overrides(
            auto_detections, auto_delete_overrides, config
        )

        # Gabungkan kotak manual sesi ini + warisan dari sesi sebelumnya (jika tidak overlap RT-DETR & belum ditutup)
        all_manual_rows = _load_manual_boxes_supabase(client, resolved_date)
        manual_raw = _select_manual_raw_for_session(
            all_manual_rows, resolved_date, resolved_session_time, auto_detections, all_override_rows
        )
        manual_enriched = (
            enrich_detections_with_grabcut(frame_path, manual_raw, config)
            if manual_raw
            else []
        )
        session_overrides = [
            r
            for r in all_override_rows
            if str(r.get("capture_date")) == resolved_date
            and str(r.get("session_time")) == resolved_session_time
        ]
        own_manual_ids = {
            str(r["id"])
            for r in all_manual_rows
            if str(r.get("capture_date")) == resolved_date
            and str(r.get("session_time")) == resolved_session_time
        }
        detections = apply_detection_overrides(
            [*auto_detections, *manual_enriched],
            session_overrides,
            config,
            protected_manual_ids=own_manual_ids,
        )

        # Subbab 3.5.3: catat waktu inferensi murni model (ONNX), FPS, CPU %, dan RAM MB
        total_predict_ms = round(elapsed_sec * 1000.0, 2)
        inference_ms = (
            engine.last_pure_inference_ms
            if engine.last_pure_inference_ms is not None
            else total_predict_ms
        )
        fps = round(1000.0 / max(inference_ms, 1e-3), 2)
        cpu_usage_pct = round(float(psutil.cpu_percent(interval=None)), 2) if psutil is not None else None
        ram_usage_mb = round(float(proc.memory_info().rss) / (1024.0 * 1024.0), 2) if proc is not None else None

        storage_path = f"{resolved_date}/{photo_stamp}_foto.jpg"
        image_url = _upload_capture_image(client, frame_path, storage_path)

        existing_report_sessions = _load_existing_report_sessions(client, resolved_date)
        historical = _load_historical_sessions(client, resolved_date)
        filtered_history = []
        for s in historical:
            if s.date == resolved_date and s.session_time == resolved_session_time:
                continue
            preserved = existing_report_sessions.get((s.date, s.session_time))
            filtered_history.append(preserved if preserved is not None else s)

        current_session = SessionDetections(
            date=resolved_date,
            session_time=resolved_session_time,
            timestamp_epoch_sec=epoch_sec,
            image_path=image_url,
            detections=detections,
            segmented_image_url=None,
        )
        all_sessions = [*filtered_history, current_session]

        report = build_spatiotemporal_report(
            sessions=all_sessions,
            target_date=resolved_date,
            config=config,
            generated_at_epoch_sec=epoch_sec,
            closed_override_events=_extract_closed_override_events(all_override_rows, all_manual_rows),
        )

        # Render overlay GrabCut memakai nomor Track ID terkunci (CHILI-001 -> #1, dst.)
        locked_tids = _match_track_ids_for_session(
            report, resolved_date, resolved_session_time, detections
        )
        segmented_local = Path(tmp_dir) / f"{photo_stamp}_segmented.jpg"
        render_grabcut_overlay(
            image_path=frame_path,
            detections=detections,
            config=config,
            output_path=segmented_local,
            debug_dir=debug_dir,
            track_ids=locked_tids,
        )
        segmented_storage_path = f"{resolved_date}/{photo_stamp}_segmented.jpg"
        segmented_image_url = _upload_capture_image(
            client, segmented_local, segmented_storage_path
        )
        current_session.segmented_image_url = segmented_image_url

    session_upsert = (
        client.table("capture_sessions")
        .upsert(
            {
                "capture_date": resolved_date,
                "session_time": resolved_session_time,
                "captured_at": now.isoformat(),
                "image_path": storage_path,
                "image_url": image_url,
                "total_detections": len(detections),
                "inference_ms": inference_ms,
                "fps": fps,
                "cpu_usage_pct": cpu_usage_pct,
                "ram_usage_mb": ram_usage_mb,
                "source": source,
            },
            on_conflict="capture_date,session_time",
        )
        .execute()
    )
    session_row = (session_upsert.data or [{}])[0]
    session_id = session_row.get("id")
    if not session_id:
        lookup = (
            client.table("capture_sessions")
            .select("id")
            .eq("capture_date", resolved_date)
            .eq("session_time", resolved_session_time)
            .limit(1)
            .execute()
        )
        session_id = lookup.data[0]["id"]

    # Simpan observasi buah cabai pada sesi saat ini (ganti jika sesi yang sama dijalankan ulang)
    client.table("chili_observations").delete().eq("session_id", session_id).execute()

    obs_rows = []
    for track in report.tracks:
        for obs in track.observations:
            if obs.date == resolved_date and obs.session_time == resolved_session_time:
                obs_rows.append(
                    {
                        "session_id": session_id,
                        "capture_date": resolved_date,
                        "session_time": resolved_session_time,
                        "track_id": track.track_id,
                        "class_id": obs.class_id,
                        "stage": obs.stage,
                        "maturity_index": obs.maturity_index,
                        "confidence": obs.confidence,
                        "bbox_x1": obs.bbox.x1,
                        "bbox_y1": obs.bbox.y1,
                        "bbox_x2": obs.bbox.x2,
                        "bbox_y2": obs.bbox.y2,
                        "grid_zone": obs.grid_zone,
                        "rate_per_day": track.rate_per_day,
                        "estimated_days_to_ripe": track.estimated_days_to_ripe,
                        "is_anomaly": obs.is_anomaly,
                        "l_avg": obs.l_star_avg,
                        "a_avg": obs.a_star_avg,
                        "b_avg": obs.b_star_avg,
                    }
                )

    if obs_rows:
        client.table("chili_observations").insert(obs_rows).execute()

    client.table("daily_reports").upsert(
        {
            "target_date": resolved_date,
            "total_sessions": report.total_sessions_processed,
            "total_tracks": report.total_tracks,
            "average_rate_per_day": report.average_rate_per_day,
            "report_json": report.to_dict(),
            "updated_at": now.isoformat(),
        },
        on_conflict="target_date",
    ).execute()

    e2e_delay_ms = round((time.perf_counter() - e2e_started) * 1000.0, 2)
    client.table("capture_sessions").update({"e2e_delay_ms": e2e_delay_ms}).eq(
        "id", session_id
    ).execute()

    return {
        "ok": True,
        "status": "ok",
        "date": resolved_date,
        "sessionTime": resolved_session_time,
        "sessionId": session_id,
        "imageUrl": image_url,
        "segmentedImageUrl": segmented_image_url,
        "detections": len(detections),
        "manualDetections": len(manual_enriched),
        "inferenceMs": inference_ms,
        "totalPredictMs": total_predict_ms,
        "fps": fps,
        "cpuUsagePct": cpu_usage_pct,
        "ramUsageMb": ram_usage_mb,
        "e2eDelayMs": e2e_delay_ms,
        "totalTracks": report.total_tracks,
        "totalSessionsProcessed": report.total_sessions_processed,
    }


def _download_image(url: str, dst_path: Path) -> Path:
    """Mengunduh foto asli Supabase dengan cache lokal di analyzer/.cache/supabase_images/
    agar tombol Sync tidak perlu mengunduh ulang foto besar setiap kali diklik."""
    import hashlib

    cache_dir = Path(__file__).resolve().parents[1] / ".cache" / "supabase_images"
    cache_key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:20] + ".jpg"
    cached_file = cache_dir / cache_key
    if cached_file.exists() and cached_file.stat().st_size > 0:
        dst_path.write_bytes(cached_file.read_bytes())
        return dst_path

    req = urllib.request.Request(url, headers={"User-Agent": "chili-analyzer/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    dst_path.write_bytes(data)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_file.write_bytes(data)
    except OSError:
        pass
    return dst_path


def sync_manual_boxes_supabase(
    config: AnalyzerConfig,
    target_date: str | None = None,
    all_dates: bool = False,
) -> dict:
    """Menghitung ulang GrabCut + CIE L*a*b* + tracking spasio-temporal untuk kotak manual & edit pot di Supabase.
    Jika all_dates=True, seluruh tanggal historis (kronologis) dihitung ulang agar laju pematangan konsisten
    setelah varietas pot diganti di pertengahan pengamatan."""
    client = create_supabase_client()
    if all_dates:
        q = client.table("capture_sessions").select("capture_date").order("capture_date")
        if target_date:
            q = q.lte("capture_date", target_date)
        rows = q.execute().data or []
        unique_dates = sorted({str(r["capture_date"]) for r in rows if r.get("capture_date")})
        if not unique_dates:
            return {
                "ok": True,
                "status": "empty",
                "allDates": True,
                "datesRecomputed": [],
                "message": "Belum ada sesi capture di Supabase untuk dihitung ulang.",
            }
        per_date_results = []
        for d in unique_dates:
            per_date_results.append(
                sync_manual_boxes_supabase(config=config, target_date=d, all_dates=False)
            )
        return {
            "ok": True,
            "status": "ok",
            "allDates": True,
            "datesRecomputed": unique_dates,
            "totalDates": len(unique_dates),
            "lastDateResult": per_date_results[-1],
        }

    config = _apply_supabase_pot_zones(client, config)
    now = now_wita()
    resolved_date = target_date or now.strftime("%Y-%m-%d")
    epoch_sec = int(now.timestamp())

    sessions_resp = (
        client.table("capture_sessions")
        .select("id, capture_date, session_time, captured_at, image_url, image_path")
        .lte("capture_date", resolved_date)
        .order("captured_at")
        .execute()
    )
    session_rows = sessions_resp.data or []
    if not session_rows:
        return {
            "ok": True,
            "status": "empty",
            "date": resolved_date,
            "message": f"Belum ada sesi capture di Supabase hingga {resolved_date}.",
        }

    existing_report_sessions = _load_existing_report_sessions(client, resolved_date)

    historical_fallback = {
        (s.date, s.session_time): s
        for s in _load_historical_sessions(client, resolved_date)
    }

    manual_rows = _load_manual_boxes_supabase(client, resolved_date)

    override_rows = _load_detection_overrides_supabase(client, resolved_date)
    overrides_by_key: dict[tuple[str, str], list[dict]] = {}
    for row in override_rows:
        key = (str(row["capture_date"]), str(row["session_time"]))
        overrides_by_key.setdefault(key, []).append(row)

    session_pot_zones = _load_session_pot_zones_supabase(client, resolved_date)

    all_sessions: list[SessionDetections] = []
    updated_session_ids: dict[tuple[str, str], str] = {}
    pending_overlays: list[tuple[SessionDetections, Path, list[RawDetection], AnalyzerConfig, dict[int, object], str, str]] = []
    manual_count_total = 0

    with tempfile.TemporaryDirectory(prefix="chili_manual_sync_") as tmp_dir:
        for row in session_rows:
            s_date = str(row["capture_date"])
            s_time = str(row["session_time"])
            key = (s_date, s_time)
            updated_session_ids[key] = str(row["id"])
            override_zones = session_pot_zones.get(key)
            session_cfg = config.with_pot_zones(override_zones) if override_zones else config

            captured_at_raw = str(row["captured_at"]).replace("Z", "+00:00")
            try:
                s_epoch = int(datetime.fromisoformat(captured_at_raw).timestamp())
            except ValueError:
                s_epoch = epoch_sec

            if s_date < resolved_date:
                # Untuk tanggal sebelumnya, utamakan data terbaru di chili_observations (historical_fallback)
                # agar hasil sync ulang hari sebelumnya (mis. ganti varietas/ref pot) otomatis terbawa ke hari ini.
                prev_sess = historical_fallback.get(key) or existing_report_sessions.get(key)
            else:
                prev_sess = existing_report_sessions.get(key) or historical_fallback.get(key)
            existing_sess = existing_report_sessions.get(key)
            raw_auto_dets = [
                d for d in (prev_sess.detections if prev_sess else []) if d.source != "manual"
            ]
            seg_url = (
                (existing_sess.segmented_image_url if existing_sess else None)
                or (prev_sess.segmented_image_url if prev_sess else None)
            )

            # Bersihkan dulu auto_dets dari bekas kotak manual yang pernah ter-load sebagai 'auto'
            # DAN terapkan warisan 'delete' false-positive sebelum memilih kotak manual warisan
            all_manual_candidates = _manual_rows_to_raw(
                [
                    r
                    for r in manual_rows
                    if (str(r.get("capture_date") or ""), str(r.get("session_time") or "")) <= key
                ]
            )
            auto_dets = _dedupe_auto_against_manual(raw_auto_dets, all_manual_candidates)
            auto_delete_overrides = _select_auto_delete_overrides_for_session(
                override_rows, s_date, s_time
            )
            auto_dets = apply_detection_overrides(auto_dets, auto_delete_overrides, session_cfg)
            manual_raw = _select_manual_raw_for_session(
                manual_rows, s_date, s_time, auto_dets, override_rows
            )
            manual_enriched: list[RawDetection] = []
            need_rerender = s_date == resolved_date and bool(row.get("image_url"))
            local_img: Path | None = None
            grabcut_cache: dict[int, object] = {}

            if need_rerender:
                local_img = Path(tmp_dir) / f"{s_date}_{s_time.replace(':', '')}.jpg"
                _download_image(str(row["image_url"]), local_img)
                auto_recomputed = (
                    enrich_detections_with_grabcut(
                        local_img, auto_dets, session_cfg, detail_cache=grabcut_cache
                    )
                    if auto_dets
                    else []
                )
                if manual_raw:
                    manual_enriched = enrich_detections_with_grabcut(
                        local_img, manual_raw, session_cfg, detail_cache=grabcut_cache
                    )
                s_overrides = overrides_by_key.get(key, [])
                own_manual_ids = {
                    str(r["id"])
                    for r in manual_rows
                    if str(r.get("capture_date")) == s_date
                    and str(r.get("session_time")) == s_time
                }
                merged_dets = apply_detection_overrides(
                    [*auto_recomputed, *manual_enriched],
                    s_overrides,
                    session_cfg,
                    protected_manual_ids=own_manual_ids,
                )
                client.table("capture_sessions").update(
                    {"total_detections": len(merged_dets)}
                ).eq("id", row["id"]).execute()
            else:
                merged_dets = prev_sess.detections if prev_sess else auto_dets

            manual_count_total += len(manual_enriched)
            sess_obj = SessionDetections(
                date=s_date,
                session_time=s_time,
                timestamp_epoch_sec=s_epoch,
                image_path=str(row["image_url"]),
                detections=merged_dets,
                segmented_image_url=seg_url,
            )
            all_sessions.append(sess_obj)
            if need_rerender and local_img is not None:
                pending_overlays.append(
                    (sess_obj, local_img, merged_dets, session_cfg, grabcut_cache, s_date, s_time)
                )

        report = build_spatiotemporal_report(
            sessions=all_sessions,
            target_date=resolved_date,
            config=config,
            generated_at_epoch_sec=epoch_sec,
            closed_override_events=_extract_closed_override_events(override_rows, manual_rows),
        )

        # Render & upload overlay GrabCut memakai nomor Track ID terkunci (CHILI-001 -> #1, dst.)
        for sess_obj, local_img, merged_dets, session_cfg, grabcut_cache, s_date, s_time in pending_overlays:
            locked_tids = _match_track_ids_for_session(report, s_date, s_time, merged_dets)
            seg_local = Path(tmp_dir) / f"{s_date}_{s_time.replace(':', '')}_segmented.jpg"
            render_grabcut_overlay(
                image_path=local_img,
                detections=merged_dets,
                config=session_cfg,
                output_path=seg_local,
                precomputed_details=grabcut_cache,
                track_ids=locked_tids,
            )
            seg_storage = f"{s_date}/{s_time.replace(':', '')}_manual_segmented.jpg"
            sess_obj.segmented_image_url = _upload_capture_image(client, seg_local, seg_storage)

    for key, sid in updated_session_ids.items():
        if key[0] != resolved_date:
            continue
        client.table("chili_observations").delete().eq("session_id", sid).execute()
        obs_rows = []
        for track in report.tracks:
            for obs in track.observations:
                if obs.date == key[0] and obs.session_time == key[1]:
                    obs_rows.append(
                        {
                            "session_id": sid,
                            "capture_date": obs.date,
                            "session_time": obs.session_time,
                            "track_id": track.track_id,
                            "class_id": obs.class_id,
                            "stage": obs.stage,
                            "maturity_index": obs.maturity_index,
                            "confidence": obs.confidence,
                            "bbox_x1": obs.bbox.x1,
                            "bbox_y1": obs.bbox.y1,
                            "bbox_x2": obs.bbox.x2,
                            "bbox_y2": obs.bbox.y2,
                            "grid_zone": obs.grid_zone,
                            "rate_per_day": track.rate_per_day,
                            "estimated_days_to_ripe": track.estimated_days_to_ripe,
                            "is_anomaly": obs.is_anomaly,
                            "l_avg": obs.l_star_avg,
                            "a_avg": obs.a_star_avg,
                            "b_avg": obs.b_star_avg,
                        }
                    )
        if obs_rows:
            client.table("chili_observations").insert(obs_rows).execute()

    client.table("daily_reports").upsert(
        {
            "target_date": resolved_date,
            "total_sessions": report.total_sessions_processed,
            "total_tracks": report.total_tracks,
            "average_rate_per_day": report.average_rate_per_day,
            "report_json": report.to_dict(),
            "updated_at": now.isoformat(),
        },
        on_conflict="target_date",
    ).execute()

    return {
        "ok": True,
        "status": "ok",
        "date": resolved_date,
        "manualBoxesEvaluated": manual_count_total,
        "totalTracks": report.total_tracks,
        "totalSessionsProcessed": report.total_sessions_processed,
    }
