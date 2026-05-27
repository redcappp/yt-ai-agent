import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from googleapiclient.errors import HttpError

from .settings import Settings, resolve_project_path
from .youtube_client import YouTubeClient

LOGGER = logging.getLogger(__name__)


class ChannelAnalyzer:
    def __init__(self, settings: Settings, youtube: YouTubeClient) -> None:
        self.settings = settings
        self.youtube = youtube
        self.reports_dir = resolve_project_path(settings.config.get("reports", {}).get("output_dir", "reports"))

    def refresh(self) -> dict[str, Any] | None:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        report: dict[str, Any] = {}
        recent_uploads: list[dict[str, Any]] = []
        try:
            today = date.today()
            report = self.youtube.channel_report(
                start_date=(today - timedelta(days=28)).isoformat(),
                end_date=today.isoformat(),
            )
        except HttpError as exc:
            LOGGER.warning(
                "YouTube Analytics report unavailable (%s); continuing with Data API stats",
                exc.resp.status,
            )
        except Exception as exc:
            LOGGER.warning("YouTube Analytics report unavailable; continuing with Data API stats: %s", exc)

        try:
            recent_uploads = self.youtube.recent_upload_performance()
        except HttpError as exc:
            LOGGER.warning("Recent upload performance unavailable (%s)", exc.resp.status)
        except Exception as exc:
            LOGGER.warning("Recent upload performance unavailable: %s", exc)

        rows = report.get("rows", [])
        totals = {
            "views": sum(row[1] for row in rows) if rows else 0,
            "estimated_minutes_watched": sum(row[2] for row in rows) if rows else 0,
            "subscribers_gained": sum(row[4] for row in rows) if rows else 0,
            "likes": sum(row[5] for row in rows) if rows else 0,
            "comments": sum(row[6] for row in rows) if rows else 0,
            "shares": sum(row[7] for row in rows) if rows else 0,
        }
        output = {
            "generated_at": datetime.utcnow().isoformat(),
            "totals_28_days": totals,
            "best_upload_hours": self._best_upload_hours(recent_uploads),
            "underperforming_uploads": self._underperforming_uploads(recent_uploads),
            "recent_uploads": recent_uploads,
            "raw": report,
        }
        (self.reports_dir / "latest_channel_report.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
        return output

    @staticmethod
    def _best_upload_hours(recent_uploads: list[dict[str, Any]]) -> list[int]:
        scores: dict[int, float] = {}
        counts: dict[int, int] = {}
        for upload in recent_uploads:
            published_at = upload.get("published_at")
            if not published_at:
                continue
            try:
                hour = datetime.fromisoformat(published_at.replace("Z", "+00:00")).hour
            except ValueError:
                continue
            score = float(upload.get("views", 0)) + float(upload.get("likes", 0)) * 5 + float(upload.get("comments", 0)) * 8
            scores[hour] = scores.get(hour, 0.0) + score
            counts[hour] = counts.get(hour, 0) + 1

        ranked = sorted(scores, key=lambda hour: scores[hour] / max(1, counts[hour]), reverse=True)
        return ranked[:4]

    @staticmethod
    def _underperforming_uploads(recent_uploads: list[dict[str, Any]]) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        weak: list[dict[str, Any]] = []
        for upload in recent_uploads:
            published_at = upload.get("published_at")
            if not published_at:
                continue
            try:
                published = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
            except ValueError:
                continue
            age_hours = max(0.0, (now - published).total_seconds() / 3600)
            views = int(upload.get("views", 0))
            if (age_hours >= 2 and views == 0) or (age_hours >= 6 and views < 10):
                weak.append(
                    {
                        **upload,
                        "age_hours": round(age_hours, 2),
                        "reason": "0 views after 2h" if views == 0 else "under 10 views after 6h",
                    }
                )
        return weak[:10]
