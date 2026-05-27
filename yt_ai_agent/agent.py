import logging
import time
from datetime import datetime, timedelta

from .analytics import ChannelAnalyzer
from .channel_setup import setup_channel
from .content_queue import ContentQueue, QueuedContent
from .generator import VideoGenerator
from .logging_config import configure_logging
from .planner import TrendPlanner
from .settings import load_settings
from .state import AgentState
from .status import StatusReporter
from .strategy import AutomationStrategy
from .youtube_client import NoYouTubeChannel, UploadQuotaExceeded, YouTubeClient

LOGGER = logging.getLogger(__name__)


class YouTubeAutomationAgent:
    def __init__(self) -> None:
        configure_logging()
        self.settings = load_settings()
        self.state = AgentState()
        self.youtube = YouTubeClient()
        self.queue = ContentQueue(self.settings)
        self.planner = TrendPlanner(self.settings, self.youtube)
        self.analyzer = ChannelAnalyzer(self.settings, self.youtube)
        self.generator = VideoGenerator(self.settings)
        self.strategy = AutomationStrategy(self.settings, self.state, self.queue)
        self.status = StatusReporter()

    def run_forever(self) -> None:
        LOGGER.info("Starting YouTube AI agent for %s", self.settings.channel_name)
        self.status.update("Starting", detail=f"Agent active for {self.settings.channel_name}", extra=self._status_extra())
        while True:
            try:
                self.run_once()
            except Exception as exc:
                LOGGER.exception("Automation cycle crashed; agent will keep running")
                self.status.update(
                    "Cycle Failed",
                    detail=f"{exc}. Keeping agent alive and retrying next cycle.",
                    level="error",
                    extra=self._status_extra(),
                )
            self.status.update(
                "Sleeping",
                detail=f"Next cycle in {self.settings.loop_seconds} seconds",
                extra=self._status_extra(),
            )
            time.sleep(self.settings.loop_seconds)

    def run_once(self) -> None:
        LOGGER.info("Running automation cycle")
        self.status.update("Analyzing Trends", detail="Reading YouTube trend signals", extra=self._status_extra())
        trend_report = self.planner.refresh()
        LOGGER.info("Trend terms: %s", ", ".join(trend_report.get("top_terms", [])[:8]))
        self.status.update("Analyzing Channel", detail="Checking channel performance and upload timing", extra=self._status_extra())
        channel_report = self.analyzer.refresh()
        self.strategy.update_timing_from_analytics(channel_report)
        self._learn_from_performance(channel_report, trend_report)
        self.status.update("Planning Content", detail="Checking what Shorts/videos are needed", extra=self._status_extra())
        self._generate_needed_content(trend_report)
        self.status.update("Upload Check", detail="Checking timing and daily limits", extra=self._status_extra())
        self._process_uploads()

    def _learn_from_performance(self, channel_report: dict | None, trend_report: dict) -> None:
        if not channel_report:
            return
        weak_uploads = channel_report.get("underperforming_uploads", [])
        if not weak_uploads:
            LOGGER.info("Performance check: no underperforming recent uploads found")
            self.status.update("Performance OK", detail="No recent uploads need rescue changes", extra=self._status_extra())
            return

        LOGGER.warning("Performance check found %d underperforming upload(s)", len(weak_uploads))
        self.status.update(
            "Improving Weak Uploads",
            detail=f"{len(weak_uploads)} recent upload(s) need better metadata",
            level="warning",
            extra=self._status_extra(),
        )
        for upload in weak_uploads[:3]:
            video_id = upload.get("video_id")
            if not video_id:
                continue
            key = f"rescue_metadata:{video_id}"
            last_updated = self.state.get_value(key)
            if last_updated and self._within_hours(last_updated, 12):
                LOGGER.info("Skipping metadata rescue for %s; updated recently", video_id)
                continue
            try:
                metadata = self.planner.rescue_metadata(upload, trend_report)
                self.youtube.update_video_metadata(video_id, metadata)
                self.state.set_value(key, datetime.utcnow().isoformat())
                LOGGER.info(
                    "Updated metadata for underperforming upload %s (%s views, %.1fh old): %s",
                    video_id,
                    upload.get("views", 0),
                    float(upload.get("age_hours", 0.0)),
                    metadata["title"],
                )
                self.status.update(
                    "Metadata Improved",
                    detail=metadata["title"],
                    extra=self._status_extra({"youtube_id": video_id, "reason": upload.get("reason", "")}),
                )
            except Exception as exc:
                LOGGER.warning("Could not update metadata for underperforming upload %s: %s", video_id, exc)
                self.status.update("Metadata Update Skipped", detail=str(exc), level="warning", extra=self._status_extra({"youtube_id": video_id}))

    def _generate_needed_content(self, trend_report: dict) -> None:
        for decision in self.strategy.generation_decisions(trend_report):
            LOGGER.info("Generating %s for topic '%s' because %s", decision.content_type, decision.topic, decision.reason)
            self.status.update(
                "Generating",
                detail=f"{decision.content_type}: {decision.topic}",
                extra=self._status_extra({"reason": decision.reason}),
            )
            try:
                asset = self.generator.generate(decision.topic, decision.content_type)
                self.state.mark_generation(decision.topic, decision.content_type, asset.video_path)
                LOGGER.info("Generated %s with metadata %s", asset.video_path, asset.metadata_path)
                self.status.update("Generated", detail=asset.title, extra=self._status_extra({"file": str(asset.video_path)}))
            except Exception:
                LOGGER.exception("Content generation failed for topic '%s'", decision.topic)
                self.status.update("Generation Failed", detail=decision.topic, level="error", extra=self._status_extra())

    def _process_uploads(self) -> None:
        quota_resume_at = self.state.get_value("upload_quota_resume_at")
        if quota_resume_at and not self._time_has_passed(quota_resume_at):
            LOGGER.info("Upload quota cooldown active until %s; skipping upload attempts", quota_resume_at)
            self.status.update(
                "Upload Cooldown",
                detail=f"YouTube quota blocked uploads. Retrying after {quota_resume_at}.",
                level="warning",
                extra=self._status_extra({"next_upload_at": quota_resume_at}),
            )
            return

        if not self.strategy.can_upload_now():
            LOGGER.info("Current time is not selected for uploading; skipping upload cycle")
            self.status.update("Waiting For Upload Time", detail="Ready content will upload during the selected window", extra=self._status_extra())
            return

        for item in self.queue.next_items():
            if not self._can_upload(item):
                continue
            self._upload_item(item)
            quota_resume_at = self.state.get_value("upload_quota_resume_at")
            if quota_resume_at and not self._time_has_passed(quota_resume_at):
                break

    def _can_upload(self, item: QueuedContent) -> bool:
        if self.state.uploaded_today("all") >= self.settings.uploads_per_day:
            return False
        if item.content_type == "short" and self.state.uploaded_today("short") >= self.settings.shorts_per_day:
            return False
        if item.content_type == "video" and self.state.uploaded_today("video") >= self.settings.videos_per_day:
            return False
        return True

    def _upload_item(self, item: QueuedContent) -> None:
        metadata = self.planner.metadata_for(item.path.name, item.content_type, item.metadata)
        try:
            self.status.update("Uploading", detail=metadata.get("title", item.path.name), extra=self._status_extra({"file": str(item.path)}))
            youtube_id = self.youtube.upload_video(item.path, metadata)
            self.state.mark_upload(item.path, item.content_type, "uploaded", youtube_id=youtube_id)
            self.state.increment_today("all")
            self.state.increment_today(item.content_type)
            moved_to = self.queue.move_uploaded(item)
            LOGGER.info("Uploaded %s as %s and moved to %s", item.path.name, youtube_id, moved_to)
            self.status.update("Uploaded", detail=metadata.get("title", item.path.name), extra=self._status_extra({"youtube_id": youtube_id}))
        except UploadQuotaExceeded as exc:
            self.state.mark_upload(item.path, item.content_type, "deferred", error=str(exc))
            resume_at = (datetime.now() + timedelta(hours=6)).isoformat(timespec="seconds")
            self.state.set_value("upload_quota_resume_at", resume_at)
            LOGGER.warning("Upload deferred for %s: %s", item.path.name, exc)
            self.status.update(
                "Upload Deferred",
                detail=f"YouTube upload quota is exhausted. Keeping video queued and retrying after {resume_at}.",
                level="warning",
                extra=self._status_extra({"file": str(item.path), "next_upload_at": resume_at}),
            )
        except NoYouTubeChannel as exc:
            self.state.mark_upload(item.path, item.content_type, "blocked", error=str(exc))
            LOGGER.warning("Upload blocked for %s: %s", item.path.name, exc)
            if self.state.get_value("channel_setup_opened") != "true":
                setup_channel(open_browser=True)
                self.state.set_value("channel_setup_opened", "true")
            self.status.update(
                "Upload Blocked",
                detail="No YouTube channel found on the authorized Google account. Create/select a channel, then re-run auth.",
                level="warning",
                extra=self._status_extra({"file": str(item.path)}),
            )
        except Exception as exc:
            self.state.mark_upload(item.path, item.content_type, "failed", error=str(exc))
            try:
                moved_to = self.queue.move_failed(item)
                LOGGER.exception("Upload failed for %s; moved to %s", item.path, moved_to)
            except PermissionError:
                LOGGER.exception("Upload failed for %s; file is still locked, leaving it queued", item.path)
            self.status.update("Upload Failed", detail=str(exc), level="error", extra=self._status_extra({"file": str(item.path)}))

    def _status_extra(self, extra: dict | None = None) -> dict:
        payload = dict(extra or {})
        quota_resume_at = self.state.get_value("upload_quota_resume_at")
        if quota_resume_at and not self._time_has_passed(quota_resume_at):
            payload["next_upload_at"] = quota_resume_at
            payload["next_upload_reason"] = "YouTube quota cooldown"
        else:
            payload["next_upload_at"] = self.strategy.next_upload_time().isoformat(timespec="seconds")
            payload["next_upload_reason"] = "configured upload window"
        payload["ready_shorts"] = self.queue.ready_count("short")
        payload["ready_videos"] = self.queue.ready_count("video")
        return payload

    @staticmethod
    def _time_has_passed(value: str) -> bool:
        try:
            return datetime.now() >= datetime.fromisoformat(value)
        except ValueError:
            return True

    @staticmethod
    def _within_hours(value: str, hours: int) -> bool:
        try:
            return datetime.utcnow() - datetime.fromisoformat(value) < timedelta(hours=hours)
        except ValueError:
            return False
