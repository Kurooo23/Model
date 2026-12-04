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

    def to_dict(self) -> dict:
        return {
            "classId": self.class_id,
            "className": self.class_name,
            "maturityIndex": self.maturity_index,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> RawDetection:
        return cls(
            class_id=int(data["classId"]),
            class_name=str(data["className"]),
            maturity_index=float(data["maturityIndex"]),
            confidence=float(data["confidence"]),
            bbox=BoundingBox.from_dict(data["bbox"]),
        )


@dataclass
class SessionDetections:
    date: str
    session_time: str
    timestamp_epoch_sec: int
    image_path: str
    detections: list[RawDetection] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "sessionTime": self.session_time,
            "timestampEpochSec": self.timestamp_epoch_sec,
            "imagePath": self.image_path,
            "detections": [d.to_dict() for d in self.detections],
        }

    @classmethod
    def from_dict(cls, data: dict) -> SessionDetections:
        return cls(
            date=str(data["date"]),
            session_time=str(data["sessionTime"]),
            timestamp_epoch_sec=int(data["timestampEpochSec"]),
            image_path=str(data["imagePath"]),
            detections=[RawDetection.from_dict(d) for d in data.get("detections", [])],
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

    def to_dict(self) -> dict:
        return {
            "date": self.date,
            "sessionTime": self.session_time,
            "timestampEpochSec": self.timestamp_epoch_sec,
            "classId": self.class_id,
            "stage": self.stage,
            "maturityIndex": self.maturity_index,
            "confidence": self.confidence,
            "bbox": self.bbox.to_dict(),
            "gridZone": self.grid_zone,
        }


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

    def to_dict(self) -> dict:
        return {
            "targetDate": self.target_date,
            "generatedAtEpochSec": self.generated_at_epoch_sec,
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
        confidence=det.confidence,
        bbox=det.bbox,
        grid_zone=det.bbox.grid_zone(),
    )


def estimate_ols_rate(observations: list[TrackObservation]) -> float | None:
    """Menghitung slope regresi linear sederhana (OLS) indeks kematangan terhadap waktu (hari)."""
    if len(observations) < 2:
        return None

    t0 = observations[0].timestamp_epoch_sec
    points = [
        ((obs.timestamp_epoch_sec - t0) / 86400.0, obs.maturity_index)
        for obs in observations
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


def _finalize_track(track: _ActiveTrack) -> ChiliTrack:
    first = track.observations[0]
    last = track.observations[-1]
    elapsed_days = (last.timestamp_epoch_sec - first.timestamp_epoch_sec) / 86400.0
    delta_maturity = last.maturity_index - first.maturity_index

    rate_per_day = estimate_ols_rate(track.observations)
    if last.maturity_index >= 1.0:
        estimated_days_to_ripe: float | None = 0.0
    elif rate_per_day is not None and rate_per_day > 0.001:
        estimated_days_to_ripe = _round_2((1.0 - last.maturity_index) / rate_per_day)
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
    )


def build_spatiotemporal_report(
    sessions: list[SessionDetections],
    target_date: str,
    config: AnalyzerConfig,
    generated_at_epoch_sec: int,
) -> AnalysisReport:
    """Menghitung asosiasi spasio-temporal lintas sesi serta estimasi laju perubahan kematangan (dM/dt)."""
    ordered_sessions = sorted(sessions, key=lambda s: (s.timestamp_epoch_sec, s.session_time))

    active_tracks: list[_ActiveTrack] = []
    next_track_num = 1

    for session in ordered_sessions:
        candidates: list[tuple[int, int, float]] = []
        for track_idx, track in enumerate(active_tracks):
            for det_idx, det in enumerate(session.detections):
                iou = track.last_bbox.iou(det.bbox)
                dist = track.last_bbox.centroid_distance(det.bbox)
                if iou >= config.iou_match_threshold or dist <= config.max_centroid_distance:
                    score = iou * 2.0 + (1.0 - min(dist, 1.0))
                    candidates.append((track_idx, det_idx, score))

        candidates.sort(key=lambda item: item[2], reverse=True)

        matched_tracks = [False] * len(active_tracks)
        matched_dets = [False] * len(session.detections)

        for track_idx, det_idx, _ in candidates:
            if matched_tracks[track_idx] or matched_dets[det_idx]:
                continue
            matched_tracks[track_idx] = True
            matched_dets[det_idx] = True
            det = session.detections[det_idx]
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

    tracks = [_finalize_track(track) for track in active_tracks]

    target_sessions = [s for s in ordered_sessions if s.date == target_date]
    total_detections_on_target_date = 0
    class_stats: dict[int, list] = {
        cls.id: [cls.name, 0, 0.0] for cls in config.classes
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

    valid_rates = [t.rate_per_day for t in tracks if t.rate_per_day is not None]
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
    )

