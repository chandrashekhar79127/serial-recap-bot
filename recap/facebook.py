"""Facebook Page video publishing through the Page videos endpoint."""
import os
import re

import requests

import config as S

VIDEO_GRAPH = "https://graph-video.facebook.com"


class FacebookPublishError(RuntimeError):
    def __init__(self, message, *, uncertain=False, status_code=0):
        super().__init__(message)
        self.uncertain = uncertain
        self.status_code = status_code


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
                  version=None):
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

    secrets = (page_token,)
    try:
        with open(path, "rb") as video:
            result = requests.post(
                f"{VIDEO_GRAPH}/{version}/{page_id}/videos",
                data={
                    "access_token": page_token,
                    "title": title,
                    "description": description,
                },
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
