from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import random
import re
from typing import Any

from .content_queue import ContentQueue
from .creative_llm import CreativeLLM
from .settings import Settings
from .state import AgentState


@dataclass(frozen=True)
class GenerationDecision:
    content_type: str
    topic: str
    reason: str


class AutomationStrategy:
    def __init__(self, settings: Settings, state: AgentState, queue: ContentQueue) -> None:
        self.settings = settings
        self.state = state
        self.queue = queue
        self.automation = settings.config.get("automation", {})
        self.generation = settings.config.get("generation", {})
        self.monetization = settings.config.get("monetization", {})
        self.optimized_upload_hours: list[int] = []
        self.llm = CreativeLLM(settings)

    def generation_decisions(self, trend_report: dict[str, Any]) -> list[GenerationDecision]:
        if not self.generation.get("enabled", True):
            return []

        max_per_cycle = int(self.generation.get("max_generations_per_cycle", 2))
        max_per_day = int(self.generation.get("max_generations_per_day", 8))
        remaining_today = max(0, max_per_day - self.state.generated_today())
        if remaining_today <= 0:
            return []
        max_per_cycle = min(max_per_cycle, remaining_today)

        buffer = self.automation.get("ready_buffer", {})
        decisions: list[GenerationDecision] = []
        top_terms = trend_report.get("top_terms", []) or self.settings.config.get("channel", {}).get("seed_keywords", [])
        recent = self.state.recent_topics()

        if self.generation.get("make_shorts", True) and self.queue.ready_count("short") < int(buffer.get("shorts", 3)):
            topic = self._pick_topic(top_terms, recent, "short")
            decisions.append(GenerationDecision("short", topic, "shorts buffer is low"))
            recent.add(topic.lower())

        if len(decisions) < max_per_cycle and self.generation.get("make_videos", True):
            if self.queue.ready_count("video") < int(buffer.get("videos", 1)):
                topic = self._pick_topic(top_terms, recent, "video")
                decisions.append(GenerationDecision("video", topic, "long-video buffer is low"))

        return decisions[:max_per_cycle]

    def can_upload_now(self) -> bool:
        if self.automation.get("upload_strategy", "auto") == "window":
            return self._inside_upload_window()

        current_hour = datetime.now().hour
        preferred = self.optimized_upload_hours or [int(hour) for hour in self.automation.get("preferred_upload_hours", [9, 13, 18, 21])]
        return self._inside_upload_window() and any(abs(current_hour - hour) <= 1 for hour in preferred)

    def update_timing_from_analytics(self, channel_report: dict[str, Any] | None) -> None:
        if not channel_report:
            return
        hours = [int(hour) for hour in channel_report.get("best_upload_hours", []) if str(hour).isdigit()]
        if hours:
            self.optimized_upload_hours = hours[:4]

    def next_upload_time(self) -> datetime:
        now = datetime.now()
        window = self.automation.get("upload_window", {})
        start_hour = int(window.get("start_hour", 0))
        end_hour = int(window.get("end_hour", 24))
        strategy = self.automation.get("upload_strategy", "auto")
        preferred = self.optimized_upload_hours or [int(hour) for hour in self.automation.get("preferred_upload_hours", [9, 13, 18, 21])]

        for day_offset in range(0, 8):
            day = (now + timedelta(days=day_offset)).date()
            hours = list(range(max(0, start_hour), min(24, end_hour)))
            if strategy != "window":
                hours = [hour for hour in sorted(set(preferred)) if start_hour <= hour < end_hour]
            for hour in hours:
                candidate = datetime.combine(day, datetime.min.time()).replace(hour=hour)
                if candidate >= now:
                    return candidate
        return now + timedelta(hours=1)

    def _inside_upload_window(self) -> bool:
        window = self.automation.get("upload_window", {})
        start_hour = int(window.get("start_hour", 0))
        end_hour = int(window.get("end_hour", 24))
        current_hour = datetime.now().hour
        return start_hour <= current_hour < end_hour

    def _pick_topic(self, terms: list[str], recent: set[str], content_type: str) -> str:
        niche = self.settings.config.get("channel", {}).get("niche", "AI automation")
        llm_idea = self.llm.generate_idea(
            content_type=content_type,
            trend_terms=[str(term) for term in terms],
            recent_topics=sorted(recent),
            niche=str(niche),
        )
        if llm_idea:
            normalized = self._normalize_topic(llm_idea)
            if normalized not in recent and not self._too_similar(normalized, recent):
                return llm_idea

        terms = self._rank_for_monetization(terms)
        candidates: list[str] = []
        for term in terms:
            candidates.extend(self._topic_candidates(str(term), content_type))

        random.Random(datetime.utcnow().strftime("%Y-%m-%d-%H")).shuffle(candidates)
        for topic in candidates:
            normalized = self._normalize_topic(topic)
            if normalized not in recent and not self._too_similar(normalized, recent):
                return topic
        return self._topic_candidates(str(niche), content_type)[0]

    @staticmethod
    def _topic_candidates(term: str, content_type: str) -> list[str]:
        term = " ".join(term.strip().split())
        term = re.sub(r"\b(workflow|workflows|quick tip|tools)\b", "", term, flags=re.IGNORECASE)
        term = " ".join(term.split()) or "AI automation"
        if content_type == "short":
            templates = [
                "3 AI tools that replace {term} busywork",
                "I tested a {term} automation in 30 seconds",
                "The {term} mistake costing creators 5 hours",
                "Build a no-code {term} bot before lunch",
                "Turn one spreadsheet into a {term} assistant",
                "Steal this {term} checklist for faster publishing",
                "Before and after: fixing a broken {term} system",
                "One prompt chain that upgrades {term}",
            ]
        else:
            templates = [
                "Build a complete {term} automation system from scratch",
                "I compared the best {term} tools for creators",
                "Turn {term} into a repeatable content engine",
                "The beginner's roadmap to profitable {term}",
                "How to sell templates around {term}",
                "Audit and rebuild a broken {term} workflow",
            ]
        return [template.format(term=term).strip() for template in templates]

    @staticmethod
    def _normalize_topic(topic: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", topic.lower()))

    @staticmethod
    def _too_similar(topic: str, recent: set[str]) -> bool:
        topic_words = set(topic.split())
        if not topic_words:
            return False
        for old in recent:
            old_words = set(re.findall(r"[a-z0-9]+", old.lower()))
            overlap = len(topic_words & old_words) / max(1, len(topic_words | old_words))
            if overlap >= 0.72:
                return True
        return False

    def _rank_for_monetization(self, terms: list[str]) -> list[str]:
        buyer_terms = [str(term).lower() for term in self.monetization.get("buyer_intent_terms", [])]

        def score(term: str) -> int:
            text = str(term).lower()
            return sum(3 for buyer in buyer_terms if buyer in text) + (2 if "tool" in text else 0) + (2 if "workflow" in text else 0)

        ranked = sorted([str(term) for term in terms], key=score, reverse=True)
        defaults = ["ai automation tools", "chatgpt workflow templates", "no code automation tools"]
        return ranked + [term for term in defaults if term not in ranked]
