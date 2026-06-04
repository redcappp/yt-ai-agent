from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .settings import Settings

LOGGER = logging.getLogger(__name__)


class CreativeLLM:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        config = settings.config.get("creative_ai", {})
        self.provider_order = [str(item) for item in config.get("provider_order", ["ollama", "pollinations"])]
        self.openai_compatible_url = str(config.get("openai_compatible_url", os.getenv("FREE_LLM_BASE_URL", "")))
        self.openai_compatible_model = str(config.get("openai_compatible_model", os.getenv("FREE_LLM_MODEL", "")))
        self.openai_compatible_key = os.getenv("FREE_LLM_API_KEY", "")
        self.openrouter_key = os.getenv("OPENROUTER_API_KEY", "")
        self.openrouter_model = str(config.get("openrouter_model", os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-8b-instruct:free")))
        self.gemini_key = os.getenv("GEMINI_API_KEY", "")
        self.gemini_model = str(config.get("gemini_model", os.getenv("GEMINI_MODEL", "gemini-2.0-flash")))
        self.ollama_url = str(config.get("ollama_url", os.getenv("OLLAMA_URL", "http://localhost:11434")))
        self.ollama_model = str(config.get("ollama_model", os.getenv("OLLAMA_MODEL", "llama3.2:3b")))
        self.pollinations_url = str(config.get("pollinations_url", "https://gen.pollinations.ai"))
        self.pollinations_model = str(config.get("pollinations_model", os.getenv("POLLINATIONS_MODEL", "openai")))
        self.pollinations_key = os.getenv("POLLINATIONS_API_KEY", "")

    def generate_content_plan(
        self,
        *,
        seed_topic: str,
        content_type: str,
        slides_count: int,
        trend_terms: list[str],
        recent_topics: list[str],
        niche: str,
    ) -> dict[str, Any] | None:
        system = "You are a practical YouTube creative director. Return valid JSON only. Be concrete, not generic."
        user = f"""
Create one original {content_type} plan for an AI automation channel.
Niche: {niche}
Seed topic: {seed_topic}
Trends: {", ".join(trend_terms[:8])}
Avoid these recent topics: {" | ".join(recent_topics[:12])}

Rules:
- Do not use the phrase "workflow quick tip".
- Make a specific use case with an input, AI step, output, and viewer payoff.
- Write exactly {slides_count} short narration lines.
- Each storyboard item needs image_prompt and motion_prompt.

Return this exact JSON shape:
{{
  "title": "specific title under 95 chars",
  "angle": "experiment",
  "viewer_payoff": "what viewer gains",
  "script_lines": ["line 1", "line 2"],
  "storyboard": [
    {{"scene": "scene", "on_screen_text": "overlay", "image_prompt": "image prompt", "motion_prompt": "motion prompt"}}
  ],
  "description": "searchable YouTube description",
  "tags": ["ai automation", "chatgpt"],
  "thumbnail_prompt": "thumbnail prompt",
  "video_prompt": "text to video prompt"
}}
"""
        return self._normalize_plan(self.generate_json(system, user, timeout=300), slides_count, seed_topic)

    def generate_idea(
        self,
        *,
        content_type: str,
        trend_terms: list[str],
        recent_topics: list[str],
        niche: str,
        lanes: list[str] | None = None,
    ) -> str | None:
        system = "You are a YouTube ideation strategist. Return valid JSON only."
        user = f"""
Invent one fresh {content_type} idea for this niche: {niche}.
Trends: {", ".join(trend_terms[:8])}
Creative lanes to rotate through: {", ".join((lanes or [])[:8])}
Avoid: {" | ".join(recent_topics[:12])}
Do not use "best X workflow quick tip", "fix your ChatGPT workflow", or another generic tools list.
Make it specific, useful, and clearly different from the Avoid list.
Pick a real viewer situation: student, creator, freelancer, small business, support team, finance/admin, marketing, or learning.
Include a concrete input, AI action, and output in the idea.
Return exactly: {{"idea":"idea under 90 chars"}}
"""
        data = self.generate_json(system, user, timeout=120)
        if not data:
            return None
        idea = str(data.get("idea", "")).strip()
        if not idea or len(idea) > 95:
            return None
        generic = {"ai automation", "productivity tools", "workflow", "chatgpt tips"}
        if idea.lower().strip(" .") in generic:
            return None
        return idea

    @staticmethod
    def _normalize_plan(data: dict[str, Any] | None, slides_count: int, seed_topic: str) -> dict[str, Any] | None:
        if not data:
            return None
        lines = data.get("script_lines", [])
        if not isinstance(lines, list):
            lines = []
        normalized_lines: list[str] = []
        for line in lines:
            if isinstance(line, dict):
                text = line.get("narration") or line.get("line") or line.get("on_screen_text") or line.get("scene") or ""
            else:
                text = line
            text = str(text).strip()
            if text:
                normalized_lines.append(text)
        lines = normalized_lines
        storyboard = data.get("storyboard", [])
        if not isinstance(storyboard, list):
            storyboard = []
        while len(lines) < slides_count:
            lines.append("Use AI on one real task, review the output, and save the repeatable step.")
        while len(storyboard) < slides_count:
            index = len(storyboard) + 1
            storyboard.append(
                {
                    "scene": f"AI automation scene {index}",
                    "on_screen_text": f"Step {index}",
                    "image_prompt": f"modern AI automation dashboard scene {index}, vertical video, clear text space",
                    "motion_prompt": f"quick cut to automation scene {index}",
                }
            )
        data["script_lines"] = lines[:slides_count]
        data["storyboard"] = storyboard[:slides_count]
        data.setdefault("title", "AI Automation Experiment")
        data.setdefault("angle", "experiment")
        topic_terms = CreativeLLM._important_terms(seed_topic)
        if not CreativeLLM._aligned(data, topic_terms) or not CreativeLLM._section_aligned(data.get("description", ""), topic_terms):
            data["title"] = seed_topic[:90]
            data["script_lines"] = CreativeLLM._repair_script(seed_topic, slides_count)
            data["description"] = (
                f"This short shows how to {seed_topic.lower()}. "
                "It covers the input, AI step, human review, and final report so the automation is practical."
            )
            data["storyboard"] = [
                {
                    "scene": f"{seed_topic} step {index + 1}",
                    "on_screen_text": f"Step {index + 1}",
                    "image_prompt": f"vertical creator tutorial scene about {seed_topic}, AI dashboard, email inbox, risk report, clear text space",
                    "motion_prompt": f"show {seed_topic} step {index + 1} with quick dashboard motion",
                }
                for index in range(slides_count)
            ]
            data["thumbnail_prompt"] = f"thumbnail for {seed_topic}, AI dashboard, refund emails, risk report"
            data["video_prompt"] = f"Create a vertical short showing {seed_topic}: messy refund emails become a clean daily risk report."
        data.setdefault("description", "\n".join(data["script_lines"]))
        data.setdefault("tags", ["ai automation", "chatgpt", "creator tools"])
        data.setdefault("thumbnail_prompt", data["storyboard"][0].get("image_prompt", "AI automation thumbnail"))
        data.setdefault("video_prompt", "Create a vertical AI automation video with quick cuts and clear steps.")
        return data

    @staticmethod
    def _important_terms(text: str) -> set[str]:
        stop = {"the", "and", "that", "into", "with", "from", "this", "using", "build", "agent", "daily"}
        return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 3 and word not in stop}

    @staticmethod
    def _aligned(data: dict[str, Any], topic_terms: set[str]) -> bool:
        if not topic_terms:
            return True
        text = json.dumps(data, ensure_ascii=False).lower()
        hits = sum(1 for term in topic_terms if term in text)
        return hits >= max(2, min(4, len(topic_terms)))

    @staticmethod
    def _section_aligned(value: object, topic_terms: set[str]) -> bool:
        if not topic_terms:
            return True
        text = str(value).lower()
        hits = sum(1 for term in topic_terms if term in text)
        return hits >= max(2, min(3, len(topic_terms)))

    @staticmethod
    def _repair_script(seed_topic: str, slides_count: int) -> list[str]:
        base = [
            f"Here is the practical build: {seed_topic}.",
            "Input: every refund email, support tag, customer name, order value, and reason.",
            "AI step: classify risk, spot repeated issues, and summarize what changed today.",
            "Human review: check the highest-risk cases before sending anything to the team.",
            "Output: one daily report with patterns, action items, and revenue at risk.",
        ]
        while len(base) < slides_count:
            base.append("Save the prompt, review the report, and improve it from real cases.")
        return base[:slides_count]

    def generate_json(self, system: str, user: str, *, timeout: int) -> dict[str, Any] | None:
        for provider in self.provider_order:
            try:
                if provider == "ollama":
                    text = self._ollama(system, user, timeout=timeout)
                elif provider == "gemini":
                    text = self._gemini(system, user, timeout=timeout)
                elif provider == "openrouter":
                    text = self._openai_compatible(
                        base_url="https://openrouter.ai/api/v1",
                        api_key=self.openrouter_key,
                        model=self.openrouter_model,
                        system=system,
                        user=user,
                        timeout=timeout,
                    )
                elif provider == "openai_compatible":
                    text = self._openai_compatible(
                        base_url=self.openai_compatible_url,
                        api_key=self.openai_compatible_key,
                        model=self.openai_compatible_model,
                        system=system,
                        user=user,
                        timeout=timeout,
                    )
                elif provider == "pollinations":
                    text = self._pollinations(system, user, timeout=timeout)
                else:
                    continue
                data = self._extract_json(text)
                if data:
                    data["_llm_provider"] = provider
                    return data
            except Exception as exc:
                LOGGER.warning("Creative LLM provider %s unavailable: %s", provider, exc)
        return None

    def _ollama(self, system: str, user: str, *, timeout: int) -> str:
        payload = {
            "model": self.ollama_model,
            "stream": False,
            "format": "json",
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": {"temperature": 0.9, "top_p": 0.92},
        }
        request = urllib.request.Request(
            f"{self.ollama_url.rstrip('/')}/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        return str(data.get("message", {}).get("content", ""))

    def _gemini(self, system: str, user: str, *, timeout: int) -> str:
        if not self.gemini_key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": 0.9,
                "responseMimeType": "application/json",
            },
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{urllib.parse.quote(self.gemini_model)}:generateContent?key={urllib.parse.quote(self.gemini_key)}"
        )
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}") from exc
        candidates = data.get("candidates", [])
        if not candidates:
            return ""
        parts = candidates[0].get("content", {}).get("parts", [])
        return "\n".join(str(part.get("text", "")) for part in parts)

    def _openai_compatible(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system: str,
        user: str,
        timeout: int,
    ) -> str:
        if not base_url:
            raise RuntimeError("OpenAI-compatible base URL is not set")
        if not api_key:
            raise RuntimeError("OpenAI-compatible API key is not set")
        if not model:
            raise RuntimeError("OpenAI-compatible model is not set")
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.9,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{base_url.rstrip('/')}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost/yt-ai-agent",
                "X-Title": "YT AI Agent",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}") from exc
        return str(data.get("choices", [{}])[0].get("message", {}).get("content", ""))

    def _pollinations(self, system: str, user: str, *, timeout: int) -> str:
        if not self.pollinations_key:
            raise RuntimeError("POLLINATIONS_API_KEY is not set")
        payload = {
            "model": self.pollinations_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.9,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            f"{self.pollinations_url.rstrip('/')}/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.pollinations_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {detail[:300]}") from exc
        return str(data.get("choices", [{}])[0].get("message", {}).get("content", ""))

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any] | None:
        text = text.strip()
        if not text:
            return None
        candidates = [text]
        match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
        if match:
            candidates.insert(0, match.group(1))
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if match:
            candidates.append(match.group(0))
        for candidate in candidates:
            try:
                data = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data
        return None
