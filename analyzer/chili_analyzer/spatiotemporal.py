from __future__ import annotations

import math
from dataclasses import dataclass, field

from chili_analyzer.config import AnalyzerConfig


@dataclass(frozen=True)
class BoundingBox:
    x1: float
    y1: float
    x2: float
    y2: float

    def centroid(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) * 0.5, (self.y1 + self.y2) * 0.5)

    def area(self) -> float:
        return max(0.0, self.x2 - self.x1) * max(0.0, self.y2 - self.y1)

    def iou(self, other: BoundingBox) -> float:
        ix1 = max(self.x1, other.x1)
        iy1 = max(self.y1, other.y1)
        ix2 = min(self.x2, other.x2)
        iy2 = min(self.y2, other.y2)
        inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
        if inter <= 0.0:
            return 0.0
        union = self.area() + other.area() - inter
        return 0.0 if union <= 0.0 else inter / union

    def centroid_distance(self, other: BoundingBox) -> float:
        ax, ay = self.centroid()
        bx, by = other.centroid()
        return math.hypot(ax - bx, ay - by)

    def grid_zone(self) -> str:
        cx, cy = self.centroid()
        if cx < 0.333:
            col = "Kiri"
        elif cx < 0.667:
            col = "Tengah"
        else:
            col = "Kanan"

        if cy < 0.333:
            row = "Atas"
        elif cy < 0.667:
            row = "Tengah"
        else:
            row = "Bawah"

        return f"{row}-{col} ({cx:.2f}, {cy:.2f})"

    def to_dict(self) -> dict:
        return {
            "x1": self.x1,
            "y1": self.y1,
            "x2": self.x2,
            "y2": self.y2,
        }

    @classmethod
    def from_dict(cls, data: dict) -> BoundingBox:
        return cls(
            x1=float(data["x1"]),
            y1=float(data["y1"]),
            x2=float(data["x2"]),
            y2=float(data["y2"]),
        )


@dataclass
class RawDetection:
    class_id: int
    class_name: str
    maturity_index: float
    confidence: float
    bbox: BoundingBox
    is_anomaly: bool = False
    l_star_avg: float | None = None
    a_star_avg: float | None = None
    b_star_avg: float | None = None
    raw_maturity_index: float | None = None
    pot_id: str | None = None
    variety: str | None = None
    source: str = "auto"
    manual_id: str | None = None
    pinned_track_id: str | None = None

    def to_dict(self) -> dict:
        out = {
            "classId": self.class_id,
            "className": self.class_name,
            "maturityIndex": self.maturity_index,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
            "isAnomaly": self.is_anomaly,
            "lStarAvg": self.l_star_avg,
            "aStarAvg": self.a_star_avg,
            "bStarAvg": self.b_star_avg,
            "source": self.source,
        }
        if self.raw_maturity_index is not None:
            out["rawMaturityIndex"] = self.raw_maturity_index
        if self.pot_id is not None:
            out["potId"] = self.pot_id
        if self.variety is not None:
            out["variety"] = self.variety
        if self.manual_id is not None:
            out["manualId"] = self.manual_id
        if self.pinned_track_id is not None:
            out["pinnedTrackId"] = self.pinned_track_id
        return out

    @classmethod
    def from_dict(cls, data: dict) -> RawDetection:
        raw_l = data.get("lStarAvg")
        raw_a = data.get("aStarAvg")
        raw_b = data.get("bStarAvg")
        raw_im = data.get("rawMaturityIndex")
        raw_pot = data.get("potId")
        raw_var = data.get("variety")
        raw_mid = data.get("manualId")
        raw_pin = data.get("pinnedTrackId")
        return cls(
            class_id=int(data["classId"]),
            class_name=str(data["className"]),
            maturity_index=float(data["maturityIndex"]),
            confidence=float(data["confidence"]),
            bbox=BoundingBox.from_dict(data["bbox"]),
            is_anomaly=bool(data.get("isAnomaly", False)),
            l_star_avg=float(raw_l) if raw_l is not None else None,
            a_star_avg=float(raw_a) if raw_a is not None else None,
            b_star_avg=float(raw_b) if raw_b is not None else None,
            raw_maturity_index=float(raw_im) if raw_im is not None else None,
            pot_id=str(raw_pot) if raw_pot is not None else None,
            variety=str(raw_var) if raw_var is not None else None,
            source=str(data.get("source") or "auto"),
            manual_id=str(raw_mid) if raw_mid is not None else None,
            pinned_track_id=str(raw_pin) if raw_pin is not None else None,
        )


@dataclass
class SessionDetections:
    date: str
    session_time: str
    timestamp_epoch_sec: int
    image_path: str
    detections: list[RawDetection] = field(default_factory=list)
    segmented_image_url: str | None = None

    def to_dict(self) -> dict:
        out = {
            "date": self.date,
            "sessionTime": self.session_time,
            "timestampEpochSec": self.timestamp_epoch_sec,
            "imagePath": self.image_path,
            "detections": [d.to_dict() for d in self.detections],
        }
        if self.segmented_image_url:
            out["segmentedImageUrl"] = self.segmented_image_url
        return out

    @classmethod
    def from_dict(cls, data: dict) -> SessionDetections:
        return cls(
            date=str(data["date"]),
            session_time=str(data["sessionTime"]),
            timestamp_epoch_sec=int(data["timestampEpochSec"]),
            image_path=str(data["imagePath"]),
            detections=[RawDetection.from_dict(d) for d in data.get("detections", [])],
            segmented_image_url=data.get("segmentedImageUrl"),
        )


@dataclass
class TrackObservation:
    date: str
    session_time: str
    timestamp_epoch_sec: int
    class_id: int
    stage: str
    maturity_index: float
    confidence: float
    bbox: BoundingBox
    grid_zone: str
    is_anomaly: bool = False
    l_star_avg: float | None = None
    a_star_avg: float | None = None
    b_star_avg: float | None = None
    raw_maturity_index: float | None = None
    pot_id: str | None = None
    variety: str | None = None
    source: str = "auto"
    manual_id: str | None = None

    def to_dict(self) -> dict:
        out = {
            "date": self.date,
            "sessionTime": self.session_time,
            "timestampEpochSec": self.timestamp_epoch_sec,
            "classId": self.class_id,
            "stage": self.stage,
            "maturityIndex": self.maturity_index,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
            "gridZone": self.grid_zone,
            "isAnomaly": self.is_anomaly,
            "lStarAvg": self.l_star_avg,
            "aStarAvg": self.a_star_avg,
            "bStarAvg": self.b_star_avg,
            "source": self.source,
        }
        if self.raw_maturity_index is not None:
            out["rawMaturityIndex"] = self.raw_maturity_index
        if self.pot_id is not None:
            out["potId"] = self.pot_id
        if self.variety is not None:
            out["variety"] = self.variety
        if self.manual_id is not None:
            out["manualId"] = self.manual_id
        return out


@dataclass
class ChiliTrack:
    track_id: str
    first_seen: str
    last_seen: str
    observation_count: int
    initial_stage: str
    current_stage: str
    initial_maturity_index: float
    current_maturity_index: float
    delta_maturity: float
    elapsed_days: float
    rate_per_day: float | None
    estimated_days_to_ripe: float | None
    grid_zone: str
    observations: list[TrackObservation]
    is_anomaly: bool = False

    def to_dict(self) -> dict:
        return {
            "trackId": self.track_id,
            "firstSeen": self.first_seen,
            "lastSeen": self.last_seen,
            "observationCount": self.observation_count,
            "initialStage": self.initial_stage,
            "currentStage": self.current_stage,
            "initialMaturityIndex": self.initial_maturity_index,
            "currentMaturityIndex": self.current_maturity_index,
            "deltaMaturity": self.delta_maturity,
            "elapsedDays": self.elapsed_days,
            "ratePerDay": self.rate_per_day,
            "estimatedDaysToRipe": self.estimated_days_to_ripe,
            "gridZone": self.grid_zone,
            "isAnomaly": self.is_anomaly,
            "observations": [obs.to_dict() for obs in self.observations],
        }


@dataclass
class ClassSummary:
    class_id: int
    stage_class: str
    object_count: int
    avg_confidence: float

    def to_dict(self) -> dict:
        return {
            "classId": self.class_id,
            "stageClass": self.stage_class,
            "objectCount": self.object_count,
            "avgConfidence": self.avg_confidence,
        }


@dataclass
class AnalysisReport:
    target_date: str
    generated_at_epoch_sec: int
    total_sessions_processed: int
    total_detections_on_target_date: int
    total_tracks: int
    average_rate_per_day: float | None
    class_summary: list[ClassSummary]
    tracks: list[ChiliTrack]
    sessions: list[SessionDetections]
    harvest_target_index: float = 40.0

    def to_dict(self) -> dict:
        return {
            "targetDate": self.target_date,
            "generatedAtEpochSec": self.generated_at_epoch_sec,
            "harvestTargetIndex": self.harvest_target_index,
            "totalSessionsProcessed": self.total_sessions_processed,
            "totalDetectionsOnTargetDate": self.total_detections_on_target_date,
            "totalTracks": self.total_tracks,
            "averageRatePerDay": self.average_rate_per_day,
            "classSummary": [c.to_dict() for c in self.class_summary],
            "tracks": [t.to_dict() for t in self.tracks],
            "sessions": [s.to_dict() for s in self.sessions],
        }


@dataclass
class _ActiveTrack:
    id: int
    last_bbox: BoundingBox
    observations: list[TrackObservation]
    closed: bool = False


def _round_2(value: float) -> float:
    return round(value, 2)


def _round_3(value: float) -> float:
    return round(value, 3)


def _to_observation(session: SessionDetections, det: RawDetection) -> TrackObservation:
    return TrackObservation(
        date=session.date,
        session_time=session.session_time,
        timestamp_epoch_sec=session.timestamp_epoch_sec,
        class_id=det.class_id,
        stage=det.class_name,
        maturity_index=det.maturity_index,
        raw_maturity_index=det.raw_maturity_index,
        confidence=det.confidence,
        bbox=det.bbox,
        grid_zone=det.bbox.grid_zone(),
        is_anomaly=det.is_anomaly,
        l_star_avg=det.l_star_avg,
        a_star_avg=det.a_star_avg,
        b_star_avg=det.b_star_avg,
        pot_id=det.pot_id,
        variety=det.variety,
        source=det.source,
        manual_id=det.manual_id,
    )


def estimate_ols_rate(observations: list[TrackObservation]) -> float | None:
    """Menghitung laju perubahan kematangan (indeks/hari) dari observasi buah sehat.

    Untuk 2 pengamatan, identik dengan Persamaan (2.4): (Im(t) - Im(t - Δt)) / Δt.
    Untuk >= 3 pengamatan, menggunakan kemiringan linear (OLS) agar tahan derau cahaya.
    """
    healthy = [obs for obs in observations if not obs.is_anomaly]
    if len(healthy) < 2:
        return None

    t0 = healthy[0].timestamp_epoch_sec
    points = [
        ((obs.timestamp_epoch_sec - t0) / 86400.0, obs.maturity_index)
        for obs in healthy
    ]

    n = float(len(points))
    mean_t = sum(t for t, _ in points) / n
    mean_m = sum(m for _, m in points) / n

    num = 0.0
    den = 0.0
    for t, m in points:
        dt = t - mean_t
        num += dt * (m - mean_m)
        den += dt * dt

    if den <= 1e-9:
        return None
    return num / den


def _finalize_track(track: _ActiveTrack, harvest_target_index: float = 40.0) -> ChiliTrack:
    first = track.observations[0]
    last = track.observations[-1]
    elapsed_days = (last.timestamp_epoch_sec - first.timestamp_epoch_sec) / 86400.0
    delta_maturity = last.maturity_index - first.maturity_index

    # Buah anomali/busuk/menghitam dikecualikan dari kalkulasi estimasi panen (Bab 1.4 & 2.5.2)
    if last.is_anomaly:
        rate_per_day = None
        estimated_days_to_ripe = None
    else:
        rate_per_day = estimate_ols_rate(track.observations)
        if last.maturity_index >= harvest_target_index:
            estimated_days_to_ripe = 0.0
        elif rate_per_day is not None and rate_per_day > 0.01:
            # Persamaan (2.5): T_panen = (I_target - Im(t)) / Laju Pematangan (hari)
            estimated_days_to_ripe = _round_2(
                (harvest_target_index - last.maturity_index) / rate_per_day
            )
        else:
            estimated_days_to_ripe = None

    return ChiliTrack(
        track_id=f"CHILI-{track.id:03d}",
        first_seen=f"{first.date} {first.session_time}",
        last_seen=f"{last.date} {last.session_time}",
        observation_count=len(track.observations),
        initial_stage=first.stage,
        current_stage=last.stage,
        initial_maturity_index=first.maturity_index,
        current_maturity_index=last.maturity_index,
        delta_maturity=_round_3(delta_maturity),
        elapsed_days=_round_3(elapsed_days),
        rate_per_day=_round_3(rate_per_day) if rate_per_day is not None else None,
        estimated_days_to_ripe=estimated_days_to_ripe,
        grid_zone=last.grid_zone,
        observations=track.observations,
        is_anomaly=last.is_anomaly,
    )


def _solve_linear_sum_assignment(cost_matrix: list[list[float]]) -> list[tuple[int, int]]:
    """Algoritma Hungarian (Kuhn-Munkres) O(n^3) murni Python tanpa dependensi eksternal.
    Mengembalikan daftar pasangan (row, col) yang meminimalkan total biaya."""
    n_rows = len(cost_matrix)
    if n_rows == 0:
        return []
    n_cols = len(cost_matrix[0])
    if n_cols == 0:
        return []

    transposed = False
    if n_rows > n_cols:
        cost_matrix = [[cost_matrix[r][c] for r in range(n_rows)] for c in range(n_cols)]
        n_rows, n_cols = n_cols, n_rows
        transposed = True

    u = [0.0] * (n_rows + 1)
    v = [0.0] * (n_cols + 1)
    p = [0] * (n_cols + 1)
    way = [0] * (n_cols + 1)

    for i in range(1, n_rows + 1):
        p[0] = i
        j0 = 0
        minv = [float("inf")] * (n_cols + 1)
        used = [False] * (n_cols + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = float("inf")
            j1 = 0
            row_cost = cost_matrix[i0 - 1]
            for j in range(1, n_cols + 1):
                if not used[j]:
                    cur = row_cost[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n_cols + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: list[tuple[int, int]] = []
    for j in range(1, n_cols + 1):
        if p[j] > 0:
            r, c = p[j] - 1, j - 1
            pairs.append((c, r) if transposed else (r, c))
    return pairs


def build_spatiotemporal_report(
    sessions: list[SessionDetections],
    target_date: str,
    config: AnalyzerConfig,
    generated_at_epoch_sec: int,
    closed_override_events: list[tuple[str, str, BoundingBox]] | None = None,
) -> AnalysisReport:
    """Menghitung asosiasi spasio-temporal lintas sesi serta estimasi laju kematangan (ΔIm/Δt).

    Menggunakan optimal linear assignment (Hungarian) berbasis jarak kuadrat centroid (d^2)
    agar pergeseran kecil pot/ranting antar sesi TIDAK PERNAH menukar ID dua cabai bertetangga.
    Jika `closed_override_events` diberikan (dari koreksi 'delete' / buah dipetik pada sesi tertentu),
    track yang cocok dengan kotak tersebut ditutup permanen mulai sesi itu ke depan sehingga
    ID track lama TIDAK PERNAH dipakai ulang oleh buah cabai baru (otomatis maupun manual)."""
    ordered_sessions = sorted(sessions, key=lambda s: (s.timestamp_epoch_sec, s.session_time))
    raw_close_events = closed_override_events or []

    # Hanya anggap delete override sebagai "tutup permanen / buah dipetik" jika pada sesi override
    # tersebut memang TIDAK ada lagi deteksi (otomatis maupun manual) di sekitar kotak yang dihapus.
    # Jika pada sesi yang sama masih ada kotak pengganti (reposisi / hapus dobel manual vs auto),
    # track lama tetap terbuka agar ID aslinya tidak pecah menjadi ID baru.
    sessions_by_key = {(s.date, s.session_time): s for s in ordered_sessions}
    close_events: list[tuple[str, str, BoundingBox]] = []
    for ov_date, ov_time, ov_bbox in raw_close_events:
        ov_sess = sessions_by_key.get((ov_date, ov_time))
        if ov_sess is not None and any(
            d.bbox.iou(ov_bbox) >= 0.15 or d.bbox.centroid_distance(ov_bbox) <= 0.045
            for d in ov_sess.detections
        ):
            continue
        close_events.append((ov_date, ov_time, ov_bbox))

    active_tracks: list[_ActiveTrack] = []
    next_track_num = 1
    max_d = max(float(config.max_centroid_distance), 0.01)
    unmatched_cost = (max_d * max_d) + 1.0
    forbidden_cost = 1e6

    for session in ordered_sessions:
        sess_key = (session.date, session.session_time)
        if close_events:
            for track in active_tracks:
                if track.closed:
                    continue
                for ov_date, ov_time, ov_bbox in close_events:
                    if (ov_date, ov_time) <= sess_key and track.last_bbox.iou(ov_bbox) >= 0.45:
                        track.closed = True
                        break

        open_indices = [idx for idx, tr in enumerate(active_tracks) if not tr.closed]
        n_dets = len(session.detections)
        matched_dets = [False] * n_dets
        matched_track_indices: set[int] = set()

        # 1) Kunci ID eksplisit (hasil fitur Edit Posisi / Ukuran di web):
        #    Meskipun kotak digeser melebihi batas max_centroid_distance (mis. > 0.045),
        #    deteksi yang membawa pinned_track_id tetap menyambung ke track ID aslinya.
        open_by_tid = {
            f"CHILI-{active_tracks[idx].id:03d}": idx for idx in open_indices
        }
        for det_idx, det in enumerate(session.detections):
            pin = (det.pinned_track_id or "").strip().upper()
            if not pin:
                continue
            target_idx = open_by_tid.get(pin)
            if target_idx is None or target_idx in matched_track_indices:
                continue
            matched_track_indices.add(target_idx)
            matched_dets[det_idx] = True
            active_tracks[target_idx].last_bbox = det.bbox
            active_tracks[target_idx].observations.append(_to_observation(session, det))

        rem_open = [idx for idx in open_indices if idx not in matched_track_indices]
        rem_dets = [idx for idx in range(n_dets) if not matched_dets[idx]]
        n_open = len(rem_open)
        n_rem_dets = len(rem_dets)

        if n_open > 0 and n_rem_dets > 0:
            # 2) Matriks biaya [n_open x (n_rem_dets + n_open)] dengan kolom dummy untuk track yang tidak cocok.
            # Biaya pasangan valid = dist^2 (dengan tie-breaker IoU sangat kecil) agar pergeseran pot
            # secara translasi tidak pernah menukar ID dua buah cabai yang berdekatan.
            valid_pairs: set[tuple[int, int]] = set()
            cost_matrix: list[list[float]] = []
            for r, track_idx in enumerate(rem_open):
                track = active_tracks[track_idx]
                row = [forbidden_cost] * (n_rem_dets + n_open)
                for c, det_idx in enumerate(rem_dets):
                    det = session.detections[det_idx]
                    iou = track.last_bbox.iou(det.bbox)
                    dist = track.last_bbox.centroid_distance(det.bbox)
                    if iou >= config.iou_match_threshold or dist <= config.max_centroid_distance:
                        valid_pairs.add((r, c))
                        row[c] = (dist * dist) - (1e-5 * iou)
                row[n_rem_dets + r] = unmatched_cost
                cost_matrix.append(row)

            for r, col in _solve_linear_sum_assignment(cost_matrix):
                if col < n_rem_dets and (r, col) in valid_pairs:
                    track_idx = rem_open[r]
                    det_idx = rem_dets[col]
                    det = session.detections[det_idx]
                    matched_dets[det_idx] = True
                    active_tracks[track_idx].last_bbox = det.bbox
                    active_tracks[track_idx].observations.append(_to_observation(session, det))

        for det_idx, det in enumerate(session.detections):
            if matched_dets[det_idx]:
                continue
            active_tracks.append(
                _ActiveTrack(
                    id=next_track_num,
                    last_bbox=det.bbox,
                    observations=[_to_observation(session, det)],
                )
            )
            next_track_num += 1

    tracks = [
        _finalize_track(track, harvest_target_index=config.harvest_target_index)
        for track in active_tracks
    ]

    target_sessions = [s for s in ordered_sessions if s.date == target_date]
    total_detections_on_target_date = 0
    # Ringkasan fase kematangan standar (Mentah, Setengah Matang, Matang; Anomali muncul jika terdeteksi)
    class_stats: dict[int, list] = {
        0: ["Mentah", 0, 0.0],
        1: ["Setengah Matang", 0, 0.0],
        2: ["Matang", 0, 0.0],
    }

    for session in target_sessions:
        for det in session.detections:
            total_detections_on_target_date += 1
            if det.class_id not in class_stats:
                class_stats[det.class_id] = [det.class_name, 0, 0.0]
            class_stats[det.class_id][1] += 1
            class_stats[det.class_id][2] += float(det.confidence)

    class_summary = [
        ClassSummary(
            class_id=class_id,
            stage_class=stage_class,
            object_count=object_count,
            avg_confidence=_round_3(conf_sum / object_count) if object_count > 0 else 0.0,
        )
        for class_id, (stage_class, object_count, conf_sum) in sorted(class_stats.items())
    ]

    valid_rates = [
        t.rate_per_day
        for t in tracks
        if not t.is_anomaly and t.rate_per_day is not None
    ]
    average_rate_per_day = (
        _round_3(sum(valid_rates) / len(valid_rates)) if valid_rates else None
    )

    return AnalysisReport(
        target_date=target_date,
        generated_at_epoch_sec=generated_at_epoch_sec,
        total_sessions_processed=len(ordered_sessions),
        total_detections_on_target_date=total_detections_on_target_date,
        total_tracks=len(tracks),
        average_rate_per_day=average_rate_per_day,
        class_summary=class_summary,
        tracks=tracks,
        sessions=ordered_sessions,
        harvest_target_index=config.harvest_target_index,
    )
