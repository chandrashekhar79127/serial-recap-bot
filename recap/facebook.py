"""Facebook Page video publishing through the Page videos endpoint."""
import datetime as dt
import os
import re

import requests

import config as S

VIDEO_GRAPH = "https://graph-video.facebook.com"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
UTC = dt.timezone.utc


class FacebookPublishError(RuntimeError):
    def __init__(self, message, *, uncertain=False, status_code=0):
        super().__init__(message)
        self.uncertain = uncertain
        self.status_code = status_code


def next_publish_slot(show_key, *, now=None):
    try:
        hour, minute = S.SHOWS[show_key]["slot"]
    except (KeyError, TypeError, ValueError) as exc:
        raise FacebookPublishError(f"No Facebook publish slot configured for {show_key}") from exc
    if now is None:
        now = dt.datetime.now(UTC)
    elif now.tzinfo is None or now.utcoffset() is None:
        raise FacebookPublishError("The publish schedule reference time must be timezone-aware")
    now = now.astimezone(UTC)
    for day_offset in range(3):
        local_date = (now.astimezone(IST) + dt.timedelta(days=day_offset)).date()
        local_slot = dt.datetime.combine(local_date, dt.time(hour, minute), tzinfo=IST)
        slot = local_slot.astimezone(UTC)
        if now + dt.timedelta(minutes=10) < slot < now + dt.timedelta(hours=30):
            return slot
    raise FacebookPublishError(f"No upcoming Facebook publish slot found for {show_key}")


def _message(response, secrets):
    try:
        body = response.json()
        error = body.get("error", body)
        message = error.get("message") or str(error)
        code = error.get("code")
        if code:
            message = f"Meta API error {code}: {message}"
    except (ValueError, AttributeError):
        message = response.text[:500] or f"HTTP {response.status_code}"
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return message[:500]


def _json(response, secrets, *, uncertain_on_server_error=False):
    if response.status_code < 200 or response.status_code >= 300:
        raise FacebookPublishError(
            _message(response, secrets),
            uncertain=uncertain_on_server_error and response.status_code >= 500,
            status_code=response.status_code,
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise FacebookPublishError("Meta returned invalid JSON") from exc
    if not isinstance(body, dict):
        raise FacebookPublishError("Meta returned an unexpected JSON response")
    if body.get("error"):
        raise FacebookPublishError(_message(response, secrets))
    return body


def publish_video(path, *, title="", description="", page_id=None, page_token=None,
                  version=None, scheduled_publish_time=None):
    page_id = page_id or os.getenv("FACEBOOK_PAGE_ID", "")
    page_token = page_token or os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", "")
    version = version or S.META_GRAPH_API_VERSION
    if not re.fullmatch(r"v\d+\.\d+", version):
        raise FacebookPublishError("META_GRAPH_API_VERSION must look like v26.0")
    missing = [name for name, value in (
        ("FACEBOOK_PAGE_ID", page_id),
        ("FACEBOOK_PAGE_ACCESS_TOKEN", page_token),
    ) if not value]
    if missing:
        raise FacebookPublishError("Missing required Facebook configuration: " + ", ".join(missing))
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise FacebookPublishError(f"Facebook video file is missing or empty: {path}")

    data = {
        "access_token": page_token,
        "title": title,
        "description": description,
        "published": "true",
    }
    if scheduled_publish_time is not None:
        if scheduled_publish_time.tzinfo is None or scheduled_publish_time.utcoffset() is None:
            raise FacebookPublishError("Scheduled publish time must include a timezone")
        scheduled_publish_time = scheduled_publish_time.astimezone(UTC)
        if scheduled_publish_time <= dt.datetime.now(UTC) + dt.timedelta(minutes=10):
            raise FacebookPublishError("Scheduled publish time must be more than 10 minutes in the future")
        data.update({
            "published": "false",
            "scheduled_publish_time": str(int(scheduled_publish_time.timestamp())),
        })

    secrets = (page_token,)
    try:
        with open(path, "rb") as video:
            result = requests.post(
                f"{VIDEO_GRAPH}/{version}/{page_id}/videos",
                data=data,
                files={"source": (os.path.basename(path), video, "video/mp4")},
                timeout=(30, 1800),
            )
    except (requests.Timeout, requests.ConnectionError) as exc:
        raise FacebookPublishError("Facebook video upload timed out; the video may already be published",
                                   uncertain=True) from exc
    body = _json(result, secrets, uncertain_on_server_error=True)
    video_id = body.get("id")
    if not video_id:
        raise FacebookPublishError("Facebook publish response did not include a video ID")
    return video_id
