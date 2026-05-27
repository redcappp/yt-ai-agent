import logging
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError, ResumableUploadError
from googleapiclient.http import MediaFileUpload
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from .auth import get_credentials

LOGGER = logging.getLogger(__name__)


class UploadQuotaExceeded(RuntimeError):
    pass


class NoYouTubeChannel(RuntimeError):
    pass


def _is_upload_quota_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "video uploads" in text and ("quota" in text or "ratelimitexceeded" in text)


def _should_retry_upload(exc: BaseException) -> bool:
    return not _is_upload_quota_error(exc)


class YouTubeClient:
    def __init__(self) -> None:
        credentials = get_credentials()
        self.youtube = build("youtube", "v3", credentials=credentials, cache_discovery=False)
        self.analytics = build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)

    def search_trends(self, keyword: str, *, max_results: int, region_code: str, relevance_language: str) -> list[dict[str, Any]]:
        request = self.youtube.search().list(
            part="snippet",
            q=keyword,
            type="video",
            order="viewCount",
            maxResults=max_results,
            regionCode=region_code,
            relevanceLanguage=relevance_language,
        )
        response = request.execute()
        return response.get("items", [])

    def channel_report(self, start_date: str, end_date: str) -> dict[str, Any]:
        request = self.analytics.reports().query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            metrics="views,estimatedMinutesWatched,averageViewDuration,subscribersGained,likes,comments,shares",
            dimensions="day",
            sort="day",
        )
        return request.execute()

    def recent_upload_performance(self, max_results: int = 50) -> list[dict[str, Any]]:
        items = self.my_channels()
        if not items:
            return []

        uploads_playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        playlist_response = self.youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_playlist,
            maxResults=max_results,
        ).execute()
        video_ids = [
            item["contentDetails"]["videoId"]
            for item in playlist_response.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        ]
        if not video_ids:
            return []

        videos_response = self.youtube.videos().list(
            part="snippet,statistics",
            id=",".join(video_ids),
            maxResults=max_results,
        ).execute()
        performance: list[dict[str, Any]] = []
        for item in videos_response.get("items", []):
            stats = item.get("statistics", {})
            snippet = item.get("snippet", {})
            performance.append(
                {
                    "video_id": item.get("id"),
                    "title": snippet.get("title", ""),
                    "description": snippet.get("description", ""),
                    "tags": snippet.get("tags", []),
                    "category_id": snippet.get("categoryId", "28"),
                    "published_at": snippet.get("publishedAt"),
                    "views": int(stats.get("viewCount", 0)),
                    "likes": int(stats.get("likeCount", 0)),
                    "comments": int(stats.get("commentCount", 0)),
                }
            )
        return performance

    def my_channels(self) -> list[dict[str, Any]]:
        response = self.youtube.channels().list(
            part="snippet,contentDetails,statistics,status",
            mine=True,
        ).execute()
        return response.get("items", [])

    def require_channel(self) -> dict[str, Any]:
        channels = self.my_channels()
        if not channels:
            raise NoYouTubeChannel(
                "The authorized Google account has no YouTube channel. Create/select a channel and re-run auth."
            )
        return channels[0]

    def upload_banner(self, image_path: Path) -> str:
        media = MediaFileUpload(str(image_path), mimetype="image/png", resumable=False)
        response = self.youtube.channelBanners().insert(media_body=media).execute()
        return response["url"]

    def update_channel_branding(
        self,
        *,
        title: str,
        description: str,
        keywords: list[str],
        country: str = "US",
        banner_url: str | None = None,
    ) -> dict[str, Any]:
        channel = self.require_channel()
        body: dict[str, Any] = {
            "id": channel["id"],
            "brandingSettings": {
                "channel": {
                    "title": title,
                    "description": description,
                    "keywords": " ".join(keywords),
                    "country": country,
                }
            },
        }
        if banner_url:
            body["brandingSettings"]["image"] = {"bannerExternalUrl": banner_url}
        return self.youtube.channels().update(part="brandingSettings", body=body).execute()

    @retry(
        wait=wait_exponential(multiplier=2, min=2, max=60),
        stop=stop_after_attempt(4),
        retry=retry_if_exception(_should_retry_upload),
        reraise=True,
    )
    def upload_video(self, file_path: Path, metadata: dict[str, Any]) -> str:
        self.require_channel()
        body = {
            "snippet": {
                "title": metadata["title"],
                "description": metadata.get("description", ""),
                "tags": metadata.get("tags", []),
                "categoryId": metadata.get("category_id", "28"),
            },
            "status": {
                "privacyStatus": metadata.get("privacy_status", "private"),
                "selfDeclaredMadeForKids": bool(metadata.get("made_for_kids", False)),
            },
        }
        media = MediaFileUpload(str(file_path), chunksize=-1, resumable=True)
        try:
            request = self.youtube.videos().insert(part="snippet,status", body=body, media_body=media)

            response = None
            while response is None:
                status, response = request.next_chunk()
                if status:
                    LOGGER.info("Upload progress for %s: %.1f%%", file_path.name, status.progress() * 100)

            return response["id"]
        except (HttpError, ResumableUploadError) as exc:
            if _is_upload_quota_error(exc):
                raise UploadQuotaExceeded("YouTube upload quota is exhausted for today") from exc
            raise
        finally:
            fd = getattr(media, "_fd", None)
            if fd:
                fd.close()

    def set_video_privacy(self, video_id: str, privacy_status: str) -> dict[str, Any]:
        body = {
            "id": video_id,
            "status": {
                "privacyStatus": privacy_status,
                "selfDeclaredMadeForKids": False,
            },
        }
        return self.youtube.videos().update(part="status", body=body).execute()

    def update_video_metadata(self, video_id: str, metadata: dict[str, Any]) -> dict[str, Any]:
        body = {
            "id": video_id,
            "snippet": {
                "title": metadata["title"],
                "description": metadata.get("description", ""),
                "tags": metadata.get("tags", []),
                "categoryId": metadata.get("category_id", "28"),
            },
        }
        return self.youtube.videos().update(part="snippet", body=body).execute()
