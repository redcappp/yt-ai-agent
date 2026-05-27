import json
import logging
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from googleapiclient.errors import HttpError

from .settings import Settings, resolve_project_path
from .youtube_client import YouTubeClient

LOGGER = logging.getLogger(__name__)


class TrendPlanner:
    def __init__(self, settings: Settings, youtube: YouTubeClient) -> None:
        self.settings = settings
        self.youtube = youtube
        self.channel = settings.config.get("channel", {})
        self.trend_config = settings.config.get("trend_analysis", {})
        self.reports_dir = resolve_project_path(settings.config.get("reports", {}).get("output_dir", "reports"))
        self.latest_keywords: list[str] = list(self.channel.get("seed_keywords", []))

    def refresh(self) -> dict[str, Any]:
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        cached = self._cached_report()
        if cached:
            self.latest_keywords = cached.get("top_terms", self.latest_keywords)
            return cached

        trend_items: list[dict[str, Any]] = []
        keywords = self.channel.get("seed_keywords", [])
        max_keywords = int(self.trend_config.get("max_keywords_per_cycle", 2))

        for keyword in keywords[:max_keywords]:
            try:
                items = self.youtube.search_trends(
                    keyword,
                    max_results=int(self.trend_config.get("max_results_per_keyword", 10)),
                    region_code=self.trend_config.get("region_code", "US"),
                    relevance_language=self.trend_config.get("relevance_language", "en"),
                )
                trend_items.extend(items)
            except HttpError as exc:
                if exc.resp.status in {403, 429}:
                    LOGGER.warning("Trend search quota/rate limit hit for keyword %s; using available trend data", keyword)
                    break
                LOGGER.warning("Trend search failed for keyword %s: %s", keyword, exc)
            except Exception as exc:
                LOGGER.warning("Trend search failed for keyword %s: %s", keyword, exc)

        keyword_counts = Counter()
        stop_words = {
            "the", "and", "for", "with", "this", "that", "you", "your", "how",
            "why", "what", "are", "can", "will", "from", "into", "amp", "new",
            "best", "free", "shorts", "video", "videos", "youtube",
        }
        for item in trend_items:
            title = item.get("snippet", {}).get("title", "")
            for token in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", title.lower()):
                if token not in stop_words:
                    keyword_counts[token] += 1

        self.latest_keywords = [word for word, _ in keyword_counts.most_common(12)] or list(keywords)
        report = {
            "generated_at": datetime.utcnow().isoformat(),
            "seed_keywords": keywords,
            "top_terms": self.latest_keywords,
            "sample_titles": [item.get("snippet", {}).get("title", "") for item in trend_items[:25]],
        }
        (self.reports_dir / "latest_trends.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report

    def _cached_report(self) -> dict[str, Any] | None:
        report_path = self.reports_dir / "latest_trends.json"
        if not report_path.exists():
            return None
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            generated_at = datetime.fromisoformat(report.get("generated_at", ""))
        except (ValueError, json.JSONDecodeError, TypeError):
            return None

        cache_hours = int(self.trend_config.get("cache_hours", 6))
        if datetime.utcnow() - generated_at <= timedelta(hours=cache_hours):
            return report
        return None

    def metadata_for(self, file_name: str, content_type: str, existing: dict[str, Any]) -> dict[str, Any]:
        if existing.get("title"):
            return existing

        base_title = Path(file_name).stem.replace("_", " ").replace("-", " ").strip().title()
        terms = self.latest_keywords[:5]
        hook = terms[0].title() if terms else "AI"
        suffix = " #Shorts" if content_type == "short" else ""
        title = f"{base_title}: {hook} Tips{suffix}"[:95]
        description = (
            f"Automated upload for {self.settings.channel_name}.\n\n"
            f"Topics: {', '.join(terms) if terms else self.channel.get('niche', '')}\n"
            "#AI #Automation #Productivity"
        )
        merged = dict(existing)
        merged.update(
            {
                "title": title,
                "description": existing.get("description", self._monetized_description(description)),
                "tags": existing.get("tags", terms[:10]),
                "privacy_status": existing.get("privacy_status", self.settings.default_privacy_status),
                "made_for_kids": existing.get("made_for_kids", False),
            }
        )
        return merged

    def rescue_metadata(self, upload: dict[str, Any], trend_report: dict[str, Any]) -> dict[str, Any]:
        terms = list(dict.fromkeys([*(trend_report.get("top_terms", []) or []), *self.latest_keywords]))[:8]
        current_title = str(upload.get("title") or "AI automation workflow")
        is_short = "#shorts" in current_title.lower() or "short" in current_title.lower()
        hook = self._title_hook(terms)
        trimmed = current_title.replace("#Shorts", "").replace("#shorts", "").strip(" -|")
        title = f"{hook}: {trimmed}"
        if is_short:
            title = f"{title} #Shorts"
        description = self._monetized_description(
            "\n".join(
                [
                    f"{hook} for creators and teams using AI automation.",
                    "",
                    f"Watch this if you want: {', '.join(terms[:5]) if terms else self.channel.get('niche', '')}.",
                    "#AI #Automation #Productivity #NoCode",
                ]
            )
        )
        tags = list(dict.fromkeys([*(upload.get("tags") or []), *terms, "ai automation", "chatgpt workflow", "no code tools"]))[:15]
        return {
            "title": title[:95],
            "description": description,
            "tags": tags,
            "category_id": upload.get("category_id", "28"),
        }

    def _monetized_description(self, base: str) -> str:
        monetization = self.settings.config.get("monetization", {})
        slots = monetization.get("offer_slots", [])
        cta = monetization.get("description_cta", "")
        disclosure = monetization.get("affiliate_disclosure", "")
        return "\n".join(
            [
                base,
                "",
                cta,
                "",
                "Resources:",
                *[f"- {slot}" for slot in slots],
                "",
                disclosure,
            ]
        ).strip()

    @staticmethod
    def _title_hook(terms: list[str]) -> str:
        for term in terms:
            clean = str(term).strip().title()
            if clean and clean.lower() not in {"chat", "gpt", "every"}:
                return f"Fix Your {clean} Workflow"
        return "Fix Your AI Workflow"
