from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import shutil
import subprocess
import textwrap
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

from .creative_llm import CreativeLLM
from .settings import Settings, resolve_project_path
from .state import AgentState

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class GeneratedAsset:
    video_path: Path
    metadata_path: Path
    title: str


class VideoGenerator:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.config = settings.config.get("generation", {})
        self.monetization = settings.config.get("monetization", {})
        content = settings.config.get("content", {})
        self.generated_dir = resolve_project_path(content.get("generated_dir", "content/generated"))
        self.shorts_dir = resolve_project_path(content.get("shorts_dir", "content/ready/shorts"))
        self.videos_dir = resolve_project_path(content.get("videos_dir", "content/ready/videos"))
        self.llm = CreativeLLM(settings)
        self.ai_config = settings.config.get("creative_ai", {})
        self.state = AgentState()

    def generate(self, topic: str, content_type: str) -> GeneratedAsset:
        profile_name = "shorts" if content_type == "short" else "videos"
        profile = self.config.get(profile_name, {})
        width = int(profile.get("width", 1080 if content_type == "short" else 1920))
        height = int(profile.get("height", 1920 if content_type == "short" else 1080))
        slides_count = int(profile.get("slides", 5 if content_type == "short" else 8))
        target_seconds = int(profile.get("target_seconds", 38 if content_type == "short" else 180))

        now = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        slug = self._slug(topic)
        work_dir = self.generated_dir / f"{now}_{slug}_{content_type}"
        work_dir.mkdir(parents=True, exist_ok=True)

        plan = self._llm_plan(topic, content_type, slides_count)
        script_lines = self._plan_script(plan, topic, content_type, slides_count)
        creative_brief = self._creative_brief(topic, content_type, script_lines, width, height, plan)
        narration_path = work_dir / "narration.wav"
        self._make_narration(" ".join(script_lines), narration_path)

        (work_dir / "creative_brief.json").write_text(json.dumps(creative_brief, indent=2), encoding="utf-8")
        ai_images = self._generate_ai_images(creative_brief, work_dir, width, height)
        destination_dir = self.shorts_dir if content_type == "short" else self.videos_dir
        destination_dir.mkdir(parents=True, exist_ok=True)
        video_path = destination_dir / f"{now}_{slug}.mp4"
        ai_video = self._generate_ai_video(creative_brief, work_dir)
        if ai_video and self.ai_config.get("use_ai_video_as_output", False):
            shutil.copy2(ai_video, video_path)
        else:
            slide_paths = self._make_slides(topic, script_lines, width, height, work_dir, creative_brief, ai_images)
            self._render_video(slide_paths, narration_path, video_path, target_seconds)

        metadata = self._metadata(topic, content_type, script_lines, creative_brief)
        metadata_path = video_path.with_suffix(".json")
        metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return GeneratedAsset(video_path=video_path, metadata_path=metadata_path, title=metadata["title"])

    def _llm_plan(self, topic: str, content_type: str, slides_count: int) -> dict[str, object] | None:
        if not self.ai_config.get("enabled", True):
            return None
        channel = self.settings.config.get("channel", {})
        trend_terms = channel.get("seed_keywords", [])
        content_strategy = self.settings.config.get("content_strategy", {})
        return self.llm.generate_content_plan(
            seed_topic=topic,
            content_type=content_type,
            slides_count=slides_count,
            trend_terms=[str(term) for term in trend_terms],
            recent_topics=sorted(self.state.recent_topics(int(content_strategy.get("diversity_memory", 40)))),
            niche=str(channel.get("niche", "AI automation")),
        )

    def _plan_script(self, plan: dict[str, object] | None, topic: str, content_type: str, slides_count: int) -> list[str]:
        lines: list[str] = []
        if plan:
            raw_lines = plan.get("script_lines", [])
            if isinstance(raw_lines, list):
                lines = [str(line).strip() for line in raw_lines if str(line).strip()]
        if not lines:
            lines = self._script(topic, content_type, slides_count)
        if len(lines) >= slides_count:
            return lines[:slides_count]
        return lines + [lines[-1]] * (slides_count - len(lines))

    def _script(self, topic: str, content_type: str, slides_count: int) -> list[str]:
        angle = self._angle(topic)
        if content_type == "short":
            lines = self._short_script(topic, angle)
        else:
            lines = self._long_script(topic, angle)
        if len(lines) >= slides_count:
            return lines[:slides_count]
        return lines + [lines[-1]] * (slides_count - len(lines))

    def _short_script(self, topic: str, angle: str) -> list[str]:
        subject = self._subject(topic)
        scripts = {
            "test": [
                f"I tested this {subject} idea so you do not waste an afternoon.",
                "Step one: give AI the raw task, the goal, and one example of good output.",
                "Step two: make it return a checklist, not a paragraph. Checklists are easier to reuse.",
                "Step three: run the same prompt twice and keep only what survives both attempts.",
                "Result: you get a repeatable mini-system, not another random prompt.",
            ],
            "mistake": [
                f"This {subject} mistake quietly kills most creator workflows.",
                "People automate the fun part first. That is backwards.",
                "Automate the repeatable bottleneck: sorting ideas, naming files, drafting outlines, or checking quality.",
                "Then add one human review step so the output still feels sharp.",
                "Fix the bottleneck first and every upload gets easier.",
            ],
            "build": [
                f"Build this {subject} automation before lunch.",
                "Input: one messy note, one link, or one spreadsheet row.",
                "AI step: turn it into a title, outline, checklist, and publishing caption.",
                "Review step: delete anything generic and add one real example.",
                "Now you have a tiny content machine you can improve every week.",
            ],
            "before_after": [
                f"Before: {subject} is scattered across tabs, notes, and half-written ideas.",
                "After: one intake form becomes a script, asset list, description, and task checklist.",
                "The trick is not more tools. It is one clear handoff between each step.",
                "Name every handoff: idea in, draft out, review done, publish ready.",
                "That is how a messy workflow becomes a system.",
            ],
        }
        return scripts.get(angle, scripts["build"])

    def _long_script(self, topic: str, angle: str) -> list[str]:
        subject = self._subject(topic)
        return [
            f"Today we are turning {subject} into a practical automation system, not just a list of tools.",
            "Start with the result: time saved, leads captured, content shipped, or errors reduced.",
            "Map the workflow as five boxes: input, research, AI generation, human review, and delivery.",
            "For each box, choose one tool and one quality check. If a step has no check, it will drift.",
            "Now build the first version with sample data. Do not optimize until it survives three real runs.",
            "Next, package the workflow as a checklist or template so it can become a repeatable asset.",
            "Finally, track views, clicks, comments, and saves. The next video should answer the strongest signal.",
            f"That is the difference between talking about {subject} and owning a system around it.",
        ]

    def _make_narration(self, text: str, output_path: Path) -> None:
        voice = self.config.get("voice", {})
        if not voice.get("enabled", True):
            self._make_silent_audio(output_path)
            return

        text_path = output_path.with_suffix(".txt")
        script_path = output_path.with_suffix(".ps1")
        text_path.write_text(text, encoding="utf-8")
        rate = int(voice.get("rate", 1))
        volume = int(voice.get("volume", 100))
        script_path.write_text(
            "\n".join(
                [
                    "$ErrorActionPreference = 'Stop'",
                    "Add-Type -AssemblyName System.Speech",
                    "$text = Get-Content -Raw -Path $args[0]",
                    "$out = $args[1]",
                    "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                    f"$synth.Rate = {rate}",
                    f"$synth.Volume = {volume}",
                    "$synth.SetOutputToWaveFile($out)",
                    "$synth.Speak($text)",
                    "$synth.Dispose()",
                ]
            ),
            encoding="utf-8",
        )
        try:
            subprocess.run(
                ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script_path), str(text_path), str(output_path)],
                check=True,
                capture_output=True,
                text=True,
            )
        except Exception:
            LOGGER.exception("Narration generation failed; using silent audio")
            self._make_silent_audio(output_path)

    def _make_silent_audio(self, output_path: Path) -> None:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        subprocess.run(
            [ffmpeg, "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "5", str(output_path)],
            check=True,
            capture_output=True,
            text=True,
        )

    def _make_slides(
        self,
        topic: str,
        lines: list[str],
        width: int,
        height: int,
        work_dir: Path,
        creative_brief: dict[str, object],
        ai_images: list[Path],
    ) -> list[Path]:
        style = self.config.get("style", {})
        palette = creative_brief.get("palette", {}) if isinstance(creative_brief.get("palette"), dict) else {}
        background = str(palette.get("background", style.get("background", "#111827")))
        accent = str(palette.get("accent", style.get("accent", "#22c55e")))
        text_color = str(palette.get("text", style.get("text", "#f9fafb")))
        muted = str(palette.get("muted", style.get("muted", "#cbd5e1")))
        paths: list[Path] = []

        for index, line in enumerate(lines, start=1):
            image = self._slide_base(width, height, background, ai_images[index - 1] if index - 1 < len(ai_images) else None)
            draw = ImageDraw.Draw(image)
            title_font = self._font(max(56, width // 18), bold=True)
            body_font = self._font(max(42, width // 26), bold=False)
            small_font = self._font(max(26, width // 48), bold=False)
            label_font = self._font(max(26, width // 54), bold=True)

            margin = int(width * 0.08)
            if not ai_images:
                self._draw_background(draw, width, height, background, accent, index)
            self._draw_scene(draw, width, height, margin, index, len(lines), accent, text_color, muted, label_font, str(creative_brief.get("visual_style", "")))

            title_y = int(height * (0.08 if height > width else 0.07))
            title = str(creative_brief.get("title") or self._display_title(topic))
            for offset, title_line in enumerate(self._wrap(title, title_font, width - margin * 2)[:2]):
                draw.text((margin, title_y + offset * int(title_font.size * 1.15)), title_line, font=title_font, fill=text_color)

            text_box_top = int(height * (0.50 if height > width else 0.58))
            text_box_bottom = height - int(height * 0.16)
            draw.rounded_rectangle(
                [margin, text_box_top - 28, width - margin, text_box_bottom],
                radius=24,
                fill="#0f172a",
                outline="#334155",
                width=2,
            )
            wrapped = self._wrap(line, body_font, width - margin * 2 - 48)
            body_top = text_box_top
            for wrapped_line in wrapped:
                draw.text((margin + 24, body_top), wrapped_line, font=body_font, fill=text_color)
                body_top += int(body_font.size * 1.35)

            footer = f"{self.settings.channel_name}  |  {index}/{len(lines)}"
            draw.text((margin, height - int(height * 0.10)), footer, font=small_font, fill=muted)
            path = work_dir / f"slide_{index:02d}.png"
            image.save(path)
            paths.append(path)
        return paths

    def _slide_base(self, width: int, height: int, background: str, ai_image: Path | None) -> Image.Image:
        if not ai_image or not ai_image.exists():
            return Image.new("RGB", (width, height), background)
        try:
            base = Image.open(ai_image).convert("RGB")
            base.thumbnail((width, height))
            canvas = Image.new("RGB", (width, height), background)
            canvas.paste(base, ((width - base.width) // 2, (height - base.height) // 2))
            overlay = Image.new("RGBA", (width, height), (0, 0, 0, 118))
            return Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
        except Exception:
            LOGGER.exception("Could not use generated AI image %s", ai_image)
            return Image.new("RGB", (width, height), background)

    def _draw_background(self, draw: ImageDraw.ImageDraw, width: int, height: int, background: str, accent: str, index: int) -> None:
        random.seed(index)
        for step in range(0, height, max(16, height // 90)):
            shade = 18 + int(20 * step / max(1, height))
            color = f"#{shade:02x}{shade + 8:02x}{shade + 18:02x}"
            draw.rectangle([0, step, width, step + max(16, height // 90)], fill=color)
        for _ in range(18):
            x = random.randint(-width // 8, width)
            y = random.randint(0, height)
            size = random.randint(max(20, width // 60), max(80, width // 16))
            outline = "#1f2937" if random.random() > 0.25 else accent
            draw.rounded_rectangle([x, y, x + size * 2, y + size], radius=16, outline=outline, width=2)

    def _draw_scene(
        self,
        draw: ImageDraw.ImageDraw,
        width: int,
        height: int,
        margin: int,
        index: int,
        total: int,
        accent: str,
        text_color: str,
        muted: str,
        label_font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        visual_style: str,
    ) -> None:
        scene_top = int(height * (0.22 if height > width else 0.20))
        scene_bottom = int(height * (0.47 if height > width else 0.54))
        style_offset = sum(ord(char) for char in visual_style) % 4
        variant = (index + style_offset) % 6
        if variant == 1:
            self._draw_workflow(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        elif variant == 2:
            self._draw_tool_cards(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        elif variant == 3:
            self._draw_dashboard(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        elif variant == 4:
            self._draw_phone_mockup(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        elif variant == 5:
            self._draw_prompt_stack(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        else:
            self._draw_split_test(draw, width, scene_top, scene_bottom, margin, accent, text_color, muted, label_font)
        self._draw_progress(draw, width, height, margin, index, total, accent)

    def _draw_workflow(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        labels = ["Input", "AI", "Review", "Publish"]
        usable = width - margin * 2
        card_w = max(120, usable // 4 - 18)
        y = top + (bottom - top) // 3
        for i, label in enumerate(labels):
            x = margin + i * (card_w + 22)
            draw.rounded_rectangle([x, y, x + card_w, y + 110], radius=22, fill="#111827", outline=accent if i == 1 else "#475569", width=3)
            draw.text((x + card_w // 2, y + 55), label, font=font, fill=text_color, anchor="mm")
            if i < len(labels) - 1:
                arrow_x = x + card_w + 6
                draw.line([arrow_x, y + 55, arrow_x + 16, y + 55], fill=muted, width=4)
                draw.polygon([(arrow_x + 18, y + 55), (arrow_x + 6, y + 45), (arrow_x + 6, y + 65)], fill=muted)

    def _draw_tool_cards(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        cards = [("Tool", "$"), ("Template", "+"), ("System", ">")]
        usable = width - margin * 2
        card_w = max(150, usable // 3 - 18)
        for i, (label, icon) in enumerate(cards):
            x = margin + i * (card_w + 24)
            y = top + 20 + (i % 2) * 18
            draw.rounded_rectangle([x, y, x + card_w, bottom - 20], radius=28, fill="#0f172a", outline="#334155", width=2)
            draw.ellipse([x + 28, y + 28, x + 98, y + 98], fill=accent)
            draw.text((x + 63, y + 63), icon, font=font, fill="#052e16", anchor="mm")
            draw.text((x + 28, y + 128), label, font=font, fill=text_color)
            draw.rounded_rectangle([x + 28, bottom - 64, x + card_w - 28, bottom - 44], radius=8, fill="#334155")
            draw.rounded_rectangle([x + 28, bottom - 64, x + card_w - 70 + i * 12, bottom - 44], radius=8, fill=accent)

    def _draw_dashboard(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        draw.rounded_rectangle([margin, top, width - margin, bottom], radius=26, fill="#020617", outline="#334155", width=2)
        labels = ["Views", "Clicks", "Leads"]
        for i, label in enumerate(labels):
            x = margin + 42
            y = top + 45 + i * max(58, (bottom - top - 90) // 3)
            draw.text((x, y), label, font=font, fill=muted)
            bar_x = x + 190
            bar_w = width - margin - bar_x - 42
            draw.rounded_rectangle([bar_x, y + 4, bar_x + bar_w, y + 30], radius=10, fill="#1e293b")
            fill_w = int(bar_w * (0.50 + i * 0.16))
            draw.rounded_rectangle([bar_x, y + 4, bar_x + fill_w, y + 30], radius=10, fill=accent)

    def _draw_phone_mockup(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        phone_w = min(width - margin * 2, int((bottom - top) * 0.62))
        phone_h = bottom - top
        x = width // 2 - phone_w // 2
        draw.rounded_rectangle([x, top, x + phone_w, top + phone_h], radius=36, fill="#020617", outline="#64748b", width=4)
        draw.rounded_rectangle([x + 26, top + 48, x + phone_w - 26, top + 120], radius=18, fill=accent)
        draw.text((x + phone_w // 2, top + 84), "SHORT", font=font, fill="#052e16", anchor="mm")
        for i in range(3):
            y = top + 158 + i * 54
            draw.rounded_rectangle([x + 34, y, x + phone_w - 34, y + 30], radius=10, fill="#1e293b")

    def _draw_prompt_stack(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        labels = ["Prompt", "Output", "Template"]
        for i, label in enumerate(labels):
            inset = i * 44
            y = top + inset
            draw.rounded_rectangle([margin + inset, y, width - margin - inset, min(bottom, y + 120)], radius=22, fill="#020617", outline=accent if i == 0 else "#475569", width=3)
            draw.text((margin + inset + 34, y + 42), label, font=font, fill=text_color)
            draw.line([margin + inset + 34, y + 82, width - margin - inset - 34, y + 82], fill=muted, width=3)

    def _draw_split_test(self, draw: ImageDraw.ImageDraw, width: int, top: int, bottom: int, margin: int, accent: str, text_color: str, muted: str, font: ImageFont.ImageFont) -> None:
        mid = width // 2
        labels = [("OLD", "#ef4444"), ("NEW", accent)]
        for i, (label, color) in enumerate(labels):
            x1 = margin if i == 0 else mid + 16
            x2 = mid - 16 if i == 0 else width - margin
            draw.rounded_rectangle([x1, top, x2, bottom], radius=28, fill="#0f172a", outline=color, width=3)
            draw.text(((x1 + x2) // 2, top + 52), label, font=font, fill=color, anchor="mm")
            for row in range(3):
                y = top + 100 + row * 46
                draw.rounded_rectangle([x1 + 34, y, x2 - 34, y + 24], radius=8, fill="#334155" if i == 0 else color)

    @staticmethod
    def _draw_progress(draw: ImageDraw.ImageDraw, width: int, height: int, margin: int, index: int, total: int, accent: str) -> None:
        y = height - int(height * 0.055)
        draw.rounded_rectangle([margin, y, width - margin, y + 10], radius=5, fill="#334155")
        fill = margin + int((width - margin * 2) * index / max(1, total))
        draw.rounded_rectangle([margin, y, fill, y + 10], radius=5, fill=accent)

    def _render_video(self, slide_paths: list[Path], narration_path: Path, output_path: Path, target_seconds: int) -> None:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        concat_path = output_path.with_suffix(".concat.txt")
        duration = max(2, math.ceil(target_seconds / max(1, len(slide_paths))))
        concat_lines: list[str] = []
        for slide in slide_paths:
            concat_lines.append(f"file '{self._ffmpeg_path(slide)}'")
            concat_lines.append(f"duration {duration}")
        concat_lines.append(f"file '{self._ffmpeg_path(slide_paths[-1])}'")
        concat_path.write_text("\n".join(concat_lines), encoding="utf-8")

        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_path),
                "-i",
                str(narration_path),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(output_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        concat_path.unlink(missing_ok=True)

    def _metadata(self, topic: str, content_type: str, script_lines: list[str], creative_brief: dict[str, object]) -> dict[str, object]:
        suffix = " #Shorts" if content_type == "short" else ""
        title_base = str(creative_brief.get("title") or self._display_title(topic))
        title = self._safe_title(title_base, suffix)
        tags = [part for part in topic.lower().replace("-", " ").split() if len(part) > 2]
        offer_slots = self.monetization.get("offer_slots", [])
        disclosure = self.monetization.get("affiliate_disclosure", "")
        cta = self.monetization.get("description_cta", "")
        description_parts = [
            str(creative_brief.get("description") or "\n".join(script_lines)),
            "",
            cta,
            "",
            "Resources:",
            *[f"- {slot}" for slot in offer_slots],
            "",
            disclosure,
            "",
            "#AI #Automation #Productivity #CreatorTools",
        ]
        return {
            "title": title,
            "description": "\n".join(part for part in description_parts if part is not None),
            "tags": self._metadata_tags(creative_brief, tags),
            "privacy_status": self.settings.default_privacy_status,
            "made_for_kids": False,
            "creative_angle": creative_brief.get("angle"),
            "visual_style": creative_brief.get("visual_style"),
            "image_prompts": creative_brief.get("image_prompts", []),
            "video_prompt": creative_brief.get("video_prompt", ""),
            "ai_video_file": creative_brief.get("ai_video_file", ""),
            "ai_video_provider": creative_brief.get("ai_video_provider", ""),
            "llm_provider": creative_brief.get("llm_provider", "local_fallback"),
        }

    def _creative_brief(
        self,
        topic: str,
        content_type: str,
        script_lines: list[str],
        width: int,
        height: int,
        plan: dict[str, object] | None,
    ) -> dict[str, object]:
        angle = str((plan or {}).get("angle") or self._angle(topic))
        palettes = [
            {"background": "#0b1020", "accent": "#22c55e", "text": "#f8fafc", "muted": "#cbd5e1"},
            {"background": "#101014", "accent": "#38bdf8", "text": "#fff7ed", "muted": "#bae6fd"},
            {"background": "#171312", "accent": "#f97316", "text": "#fefce8", "muted": "#fed7aa"},
            {"background": "#081c15", "accent": "#d9ed92", "text": "#f8fafc", "muted": "#b7e4c7"},
            {"background": "#1f1025", "accent": "#f0abfc", "text": "#faf5ff", "muted": "#e9d5ff"},
        ]
        visual_styles = ["app demo", "split-screen experiment", "dashboard teardown", "prompt stack", "creator desk", "automation map"]
        seed = sum(ord(char) for char in topic + content_type)
        rng = random.Random(seed)
        style = rng.choice(visual_styles)
        subject = self._subject(topic)
        storyboard = (plan or {}).get("storyboard", [])
        image_prompts = self._plan_image_prompts(storyboard, script_lines, topic, style, width, height)
        return {
            "title": str((plan or {}).get("title") or self._display_title(topic)),
            "angle": angle,
            "visual_style": style,
            "palette": rng.choice(palettes),
            "description": str((plan or {}).get("description") or ""),
            "tags": (plan or {}).get("tags", []),
            "storyboard": storyboard if isinstance(storyboard, list) else [],
            "image_prompts": image_prompts,
            "thumbnail_prompt": str((plan or {}).get("thumbnail_prompt") or image_prompts[0]),
            "video_prompt": str(
                (plan or {}).get("video_prompt")
                or f"Create a {content_type} about {subject} using a {style} visual style. Show distinct scenes, quick cuts, animated UI panels, before/after contrast, and clear creator workflow outcomes."
            ),
            "llm_provider": str((plan or {}).get("_llm_provider") or "local_fallback"),
        }

    def _plan_image_prompts(
        self,
        storyboard: object,
        script_lines: list[str],
        topic: str,
        style: str,
        width: int,
        height: int,
    ) -> list[str]:
        prompts: list[str] = []
        if isinstance(storyboard, list):
            for scene in storyboard:
                if isinstance(scene, dict):
                    prompt = str(scene.get("image_prompt", "")).strip()
                    if prompt:
                        prompts.append(prompt)
        subject = self._subject(topic)
        while len(prompts) < len(script_lines):
            prompts.append(
                f"{style} scene for {subject}, cinematic AI automation tutorial, clear negative space for text, modern creator workspace, slide {len(prompts) + 1}, {width}x{height}"
            )
        return prompts[: len(script_lines)]

    def _generate_ai_images(self, creative_brief: dict[str, object], work_dir: Path, width: int, height: int) -> list[Path]:
        if not self.ai_config.get("image_generation_enabled", False):
            return []
        api_key = self.llm.pollinations_key
        if not api_key:
            LOGGER.info("AI image generation skipped; POLLINATIONS_API_KEY is not set")
            return []
        prompts = creative_brief.get("image_prompts", [])
        if not isinstance(prompts, list):
            return []
        paths: list[Path] = []
        max_images = int(self.ai_config.get("max_generated_images_per_video", 2))
        for index, prompt in enumerate(prompts[:max_images], start=1):
            path = work_dir / f"ai_scene_{index:02d}.jpg"
            try:
                url = (
                    f"{self.llm.pollinations_url.rstrip('/')}/image/"
                    f"{urllib.parse.quote(str(prompt))}?width={width}&height={height}&nologo=true&private=true"
                )
                request = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
                with urllib.request.urlopen(request, timeout=90) as response:
                    path.write_bytes(response.read())
                paths.append(path)
                LOGGER.info("Generated AI image scene %s", path)
            except Exception as exc:
                LOGGER.warning("AI image generation failed for slide %s: %s", index, exc)
        return paths

    def _generate_ai_video(self, creative_brief: dict[str, object], work_dir: Path) -> Path | None:
        if not self.ai_config.get("video_generation_enabled", False):
            return None
        prompt = str(creative_brief.get("video_prompt", "")).strip()
        if not prompt:
            return None
        providers = [str(provider) for provider in self.ai_config.get("video_provider_order", ["huggingface", "pollinations"])]
        for provider in providers:
            if provider == "huggingface":
                path = self._generate_huggingface_video(prompt, creative_brief, work_dir)
            elif provider == "pollinations":
                path = self._generate_pollinations_video(prompt, creative_brief, work_dir)
            else:
                LOGGER.info("Unknown AI video provider '%s'; skipping", provider)
                path = None
            if path:
                return path
        return None

    def _generate_huggingface_video(self, prompt: str, creative_brief: dict[str, object], work_dir: Path) -> Path | None:
        api_key = os.getenv("HF_TOKEN", "")
        if not api_key:
            LOGGER.info("Hugging Face video generation skipped; HF_TOKEN is not set")
            return None
        provider = os.getenv("HF_VIDEO_PROVIDER", str(self.ai_config.get("huggingface_provider", "fal-ai")))
        model = os.getenv("HF_VIDEO_MODEL", str(self.ai_config.get("huggingface_video_model", "Wan-AI/Wan2.2-TI2V-5B")))
        frames = float(self.ai_config.get("huggingface_video_frames", 49))
        steps = int(self.ai_config.get("huggingface_video_steps", 24))
        path = work_dir / "huggingface_generated_video.mp4"
        try:
            from huggingface_hub import InferenceClient

            client = InferenceClient(provider=provider, api_key=api_key, timeout=300)
            video = client.text_to_video(
                prompt,
                model=model,
                num_frames=frames,
                num_inference_steps=steps,
                negative_prompt=["blurry text", "watermark", "logo", "distorted UI", "low quality"],
            )
            path.write_bytes(video)
            if path.stat().st_size < 100_000:
                LOGGER.warning("Hugging Face video generation returned a tiny file; ignoring %s", path)
                path.unlink(missing_ok=True)
                return None
            creative_brief["ai_video_file"] = str(path)
            creative_brief["ai_video_provider"] = f"huggingface:{provider}:{model}"
            LOGGER.info("Generated Hugging Face AI video scene %s", path)
            return path
        except KeyError as exc:
            LOGGER.warning(
                "Hugging Face video generation failed because the provider response did not include %s. "
                "Check HF_TOKEN Inference Providers permission, provider credits, and model availability.",
                exc,
            )
            return None
        except Exception as exc:
            LOGGER.warning("Hugging Face video generation failed: %s", exc)
            return None

    def _generate_pollinations_video(self, prompt: str, creative_brief: dict[str, object], work_dir: Path) -> Path | None:
        api_key = self.llm.pollinations_key
        if not api_key:
            LOGGER.info("Pollinations video generation skipped; POLLINATIONS_API_KEY is not set")
            return None
        path = work_dir / "pollinations_generated_video.mp4"
        try:
            url = f"{self.llm.pollinations_url.rstrip('/')}/video/{urllib.parse.quote(prompt)}"
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
            with urllib.request.urlopen(request, timeout=240) as response:
                path.write_bytes(response.read())
            if path.stat().st_size < 100_000:
                LOGGER.warning("AI video generation returned a tiny file; ignoring %s", path)
                path.unlink(missing_ok=True)
                return None
            creative_brief["ai_video_file"] = str(path)
            creative_brief["ai_video_provider"] = "pollinations"
            LOGGER.info("Generated Pollinations AI video scene %s", path)
            return path
        except Exception as exc:
            LOGGER.warning("Pollinations video generation failed: %s", exc)
            return None

    @staticmethod
    def _metadata_tags(creative_brief: dict[str, object], fallback_tags: list[str]) -> list[str]:
        tags = creative_brief.get("tags", [])
        if isinstance(tags, list):
            values = [str(tag).strip().lower() for tag in tags if str(tag).strip()]
        else:
            values = []
        values.extend(fallback_tags)
        values.extend(["ai", "automation", "productivity", "chatgpt", "creator tools"])
        return sorted(set(values))[:15]

    @staticmethod
    def _angle(topic: str) -> str:
        text = topic.lower()
        if any(word in text for word in ["tested", "compared", "review"]):
            return "test"
        if any(word in text for word in ["mistake", "costing", "broken"]):
            return "mistake"
        if any(word in text for word in ["before and after", "fixing", "rebuild"]):
            return "before_after"
        return "build"

    @staticmethod
    def _subject(topic: str) -> str:
        text = re.sub(r"\b(3|i|tested|this|the|mistake|costing|creators|5|hours|build|a|no-code|before|lunch|turn|one|into|assistant|steal|checklist|faster|publishing|before|and|after|fixing|broken)\b", " ", topic, flags=re.IGNORECASE)
        return " ".join(text.split()) or topic

    @staticmethod
    def _display_title(topic: str) -> str:
        return topic[:1].upper() + topic[1:]

    @staticmethod
    def _safe_title(title_base: str, suffix: str, limit: int = 95) -> str:
        title_base = " ".join(title_base.split()).strip()
        if not suffix or suffix.lower() in title_base.lower():
            return title_base[:limit].rstrip()
        room = max(0, limit - len(suffix))
        return f"{title_base[:room].rstrip()}{suffix}"

    @staticmethod
    def _slug(value: str) -> str:
        cleaned = "".join(char.lower() if char.isalnum() else "-" for char in value)
        return "-".join(part for part in cleaned.split("-") if part)[:60] or "video"

    @staticmethod
    def _ffmpeg_path(path: Path) -> str:
        return str(path.resolve()).replace("\\", "/").replace("'", "'\\''")

    @staticmethod
    def _font(size: int, *, bold: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        candidates = [
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        ]
        for candidate in candidates:
            if Path(candidate).exists():
                return ImageFont.truetype(candidate, size=size)
        return ImageFont.load_default()

    @staticmethod
    def _wrap(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_width: int) -> list[str]:
        probe = Image.new("RGB", (10, 10))
        draw = ImageDraw.Draw(probe)
        words = textwrap.wrap(text, width=28)
        lines: list[str] = []
        for chunk in words:
            line = ""
            for word in chunk.split():
                candidate = f"{line} {word}".strip()
                bbox = draw.textbbox((0, 0), candidate, font=font)
                if bbox[2] <= max_width:
                    line = candidate
                else:
                    if line:
                        lines.append(line)
                    line = word
            if line:
                lines.append(line)
        return lines
