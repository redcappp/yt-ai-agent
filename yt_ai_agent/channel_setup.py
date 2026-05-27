import json
import os
import webbrowser
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .paths import ROOT
from .settings import load_settings
from .status import StatusReporter
from .youtube_client import NoYouTubeChannel, YouTubeClient

BRAND_DIR = ROOT / "brand"
LOGO_PATH = BRAND_DIR / "automation_forge_ai_logo.png"
BANNER_PATH = BRAND_DIR / "automation_forge_ai_banner.png"
PROFILE_PATH = BRAND_DIR / "channel_profile.json"
CREATE_CHANNEL_URL = "https://www.youtube.com/channel_switcher"


def setup_channel(open_browser: bool = True) -> None:
    settings = load_settings()
    status = StatusReporter()
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    _write_profile(settings.channel_name)
    _make_logo(settings.channel_name)
    _make_banner(settings.channel_name)

    youtube = YouTubeClient()
    channels = youtube.my_channels()
    if not channels:
        status.update(
            "Channel Setup Needed",
            detail="YouTube channel does not exist yet. Browser opened to create/select one.",
            level="warning",
            extra={"url": CREATE_CHANNEL_URL, "logo": str(LOGO_PATH), "banner": str(BANNER_PATH)},
        )
        if open_browser:
            webbrowser.open(CREATE_CHANNEL_URL)
            os.startfile(BRAND_DIR)
        print("No YouTube channel found on this Google account.")
        print(f"Opened: {CREATE_CHANNEL_URL}")
        print(f"Logo: {LOGO_PATH}")
        print(f"Banner: {BANNER_PATH}")
        print("Create/select the channel, then run: python -m yt_ai_agent setup-channel")
        return

    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    banner_url = youtube.upload_banner(BANNER_PATH)
    updated = youtube.update_channel_branding(
        title=profile["title"],
        description=profile["description"],
        keywords=profile["keywords"],
        country=profile["country"],
        banner_url=banner_url,
    )
    status.update(
        "Channel Branded",
        detail=f"Updated {profile['title']} branding and banner.",
        extra={"channel_id": updated.get("id"), "banner": str(BANNER_PATH)},
    )
    print(f"Channel branded: {profile['title']} ({updated.get('id')})")


def _write_profile(channel_name: str) -> None:
    profile = {
        "title": channel_name,
        "handle_preference": "@AutomationForgeAI",
        "country": "US",
        "description": (
            "Automation Forge AI builds practical AI automation workflows for creators, freelancers, and small teams. "
            "Expect no-code systems, ChatGPT workflows, tool comparisons, productivity templates, and monetization-focused tutorials."
        ),
        "keywords": [
            "AI automation",
            "ChatGPT workflows",
            "no code automation",
            "creator tools",
            "productivity systems",
            "faceless YouTube",
            "AI agents",
            "workflow templates",
        ],
    }
    PROFILE_PATH.write_text(json.dumps(profile, indent=2), encoding="utf-8")


def _make_logo(channel_name: str) -> None:
    image = Image.new("RGB", (800, 800), "#111827")
    draw = ImageDraw.Draw(image)
    accent = "#22c55e"
    white = "#f9fafb"
    font_big = _font(138, bold=True)
    font_small = _font(42, bold=False)
    draw.ellipse([110, 110, 690, 690], outline=accent, width=18)
    draw.rounded_rectangle([205, 250, 595, 390], radius=28, fill=accent)
    draw.text((400, 305), "AF", font=font_big, fill="#052e16", anchor="mm")
    draw.text((400, 525), channel_name.upper(), font=font_small, fill=white, anchor="mm")
    image.save(LOGO_PATH)


def _make_banner(channel_name: str) -> None:
    image = Image.new("RGB", (2560, 1440), "#111827")
    draw = ImageDraw.Draw(image)
    accent = "#22c55e"
    white = "#f9fafb"
    muted = "#cbd5e1"
    title_font = _font(122, bold=True)
    body_font = _font(54, bold=False)
    small_font = _font(34, bold=False)
    draw.rectangle([0, 0, 2560, 1440], fill="#111827")
    draw.rounded_rectangle([360, 430, 2200, 990], radius=36, outline=accent, width=8)
    draw.rounded_rectangle([430, 520, 760, 670], radius=30, fill=accent)
    draw.text((595, 595), "AF", font=title_font, fill="#052e16", anchor="mm")
    draw.text((840, 545), channel_name, font=title_font, fill=white)
    draw.text((840, 705), "AI automation workflows, creator tools, and monetization systems", font=body_font, fill=muted)
    draw.text((840, 830), "New practical workflows every week", font=small_font, fill=accent)
    image.save(BANNER_PATH)


def _font(size: int, *, bold: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default()

