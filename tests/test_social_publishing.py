import json
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "recap"))

import config
import facebook
import feed
import publishing_state


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.body = body
        self.status_code = status_code
        self.text = json.dumps(body)

    def json(self):
        return self.body


class PublishingStateTests(unittest.TestCase):
    def test_facebook_state_is_persistent(self):
        with tempfile.TemporaryDirectory() as folder:
            publishing_state.update("kaisi", "source-1", "facebook", "in_progress", base=folder)
            publishing_state.update("kaisi", "source-1", "facebook", "success", media_id="fb-1", base=folder)

            self.assertEqual(publishing_state.platform_status("kaisi", "source-1", "facebook", folder), "success")
            entry = publishing_state.get_entry("kaisi", "source-1", folder)
            self.assertEqual(entry["platforms"]["facebook"]["media_id"], "fb-1")
            saved = json.loads((Path(folder) / "state" / "kaisi_publishing.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["source-1"]["platforms"]["facebook"]["status"], "success")

    def test_uncertain_result_is_not_returned_for_automatic_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            publishing_state.update("kaisi", "source-1", "facebook", "uncertain", base=folder)
            self.assertEqual(publishing_state.failed_platforms("kaisi", ["facebook"], folder), "")

    def test_concurrent_workers_can_claim_a_destination_only_once(self):
        with tempfile.TemporaryDirectory() as folder:
            with ThreadPoolExecutor(max_workers=8) as pool:
                claimed = list(pool.map(
                    lambda _: publishing_state.claim("kaisi", "source-1", "facebook", base=folder),
                    range(8),
                ))
            self.assertEqual(sum(claimed), 1)
            self.assertEqual(publishing_state.get_entry("kaisi", "source-1", folder)
                             ["platforms"]["facebook"]["attempts"], 1)


class FacebookPublisherTests(unittest.TestCase):
    def test_direct_video_upload_uses_page_id_and_page_access_token(self):
        with tempfile.TemporaryDirectory() as folder:
            video_path = Path(folder) / "landscape.mp4"
            video_path.write_bytes(b"synthetic-video")
            with mock.patch.object(
                facebook.requests, "post", return_value=FakeResponse({"id": "page-video-1"}),
            ) as post:
                video_id = facebook.publish_video(
                    str(video_path),
                    title="Title",
                    description="Description",
                    page_id="page-1",
                    page_token="page-token",
                    version="v26.0",
                )

        self.assertEqual(video_id, "page-video-1")
        self.assertEqual(post.call_args.args[0], "https://graph-video.facebook.com/v26.0/page-1/videos")
        self.assertEqual(post.call_args.kwargs["data"], {
            "access_token": "page-token",
            "title": "Title",
            "description": "Description",
        })
        self.assertEqual(post.call_args.kwargs["files"]["source"][0], "landscape.mp4")
        self.assertEqual(post.call_args.kwargs["files"]["source"][2], "video/mp4")

    def test_api_error_redacts_access_tokens(self):
        response = FakeResponse({"error": {"message": "bad token secret-value"}}, status_code=400)
        with self.assertRaises(facebook.FacebookPublishError) as raised:
            facebook._json(response, ("secret-value",))
        self.assertNotIn("secret-value", str(raised.exception))

    def test_upload_timeout_is_marked_uncertain(self):
        with tempfile.TemporaryDirectory() as folder:
            video_path = Path(folder) / "landscape.mp4"
            video_path.write_bytes(b"synthetic-video")
            with mock.patch.object(facebook.requests, "post", side_effect=facebook.requests.Timeout):
                with self.assertRaises(facebook.FacebookPublishError) as raised:
                    facebook.publish_video(
                        str(video_path), page_id="page-1", page_token="page-token",
                    )
        self.assertTrue(raised.exception.uncertain)

    def test_missing_credentials_and_video_are_reported(self):
        with self.assertRaisesRegex(facebook.FacebookPublishError, "FACEBOOK_PAGE_ACCESS_TOKEN"):
            facebook.publish_video("missing.mp4", page_id="page", page_token="")


class FacebookOnlyFeedTests(unittest.TestCase):
    def test_legacy_completed_episode_is_available_until_facebook_succeeds(self):
        source = {
            "id": "source-1",
            "title": "Kaisi Teri Dillagi Full Episode Episode 10",
            "published": "",
        }
        with tempfile.TemporaryDirectory() as folder:
            state_dir = Path(folder) / "state"
            state_dir.mkdir()
            (state_dir / "kaisi.json").write_text(json.dumps(["source-1", "ep:10"]), encoding="utf-8")
            with mock.patch.object(config, "BASE", folder), \
                    mock.patch.object(feed, "recent_uploads", return_value=[source]):
                episode = feed.find_episode("kaisi", allow_processed_for_facebook=True)
                self.assertEqual(episode["id"], "source-1")

                publishing_state.update(
                    "kaisi", "source-1", "facebook", "success", media_id="page-video-1",
                )
                self.assertIsNone(feed.find_episode("kaisi", allow_processed_for_facebook=True))


if __name__ == "__main__":
    unittest.main()
