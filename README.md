# Serial recap bot (Dangal TV serials -> 2-3 min "motion comic" recaps), standalone repo

## Facebook-only publishing
This bot publishes recap videos to a Facebook Page only. It reads Dangal TV's public YouTube feed to find source episodes, but it does not upload to YouTube or Instagram. The midnight batch schedules each Facebook video for its show's IST slot; set the manual `publish_now` input to `true` to publish immediately instead.

The daily batch covers these shows:

| Show Key | Serial Name | Daily Facebook slot (IST) |
| :--- | :--- | :--- |
| `kaisi` | Kaisi Teri Dillagi (कैसी तेरी दिल्लगी) | 09:00 AM |
| `bhabhi` | Hamari Bhabhi Number 1 (हमारी भाभी नंबर 1) | 10:00 AM |
| `sohni` | Sohni Aur Nahi Koi Honi (सोहनी और नहीं कोई होनी) | 11:00 AM |
| `rimjhim` | Rimjhim Choti Umar Bada Safar (रिमझिम छोटी उम्र बड़ा सफर) | 12:00 PM |
| `mannsundar` | Mann Sundar (मन सुंदर) | 01:00 PM |
| `atisundar` | Mann Atisundar (मन अतिसुंदर) | 02:00 PM |
| `patibrahma` | Pati Brahmachari (पति ब्रह्मचारी) | 03:00 PM |
| `ishq` | Ishq Junooni (इश्क़ जुनूनी) | 04:00 PM |
| `saanche` | Saanche Darbar Ki Jai Dhyanu Bhagat Ki Amar Kahani (सांचे दरबार की जय ध्यानु भगत की अमर कहानी) | 12:30 PM |

Each uploaded video gets a generated description with the show name, source and target episode/date, show-specific Hindi/English search phrases and hashtags, the recap/prediction, and the official source episode link. Search terms are generated for the next-day (+1) and two-day-ahead (+2) episode/date only, not for the source day. The description identifies the upload as a recap, not as the full episode.

Example description for [Mann Atisundar episode 1193](./examples/mann_atisundar_MZLmmpAv87Q_description.txt).

## Why We Don't Use GitHub's Built-In Cron (And How to Trigger at 12:00 AM IST Sharp for Free)
GitHub's internal `schedule:` cron frequently delays runs by 30–90 minutes or drops them during peak hours. Instead, this repo uses **external `workflow_dispatch` / `repository_dispatch`** triggered at **12:00 AM IST sharp**:

1. **Option A — Google Apps Script (`scheduler/google_apps_script.gs`, Recommended & 100% Free)**:
   - Open [script.google.com](https://script.google.com), create a project, and paste `scheduler/google_apps_script.gs`.
   - Add `GITHUB_PAT` under Apps Script **Project Settings → Script Properties** (a token with repository read and workflow permissions; do not hardcode it).
   - Run `setupTriggers()` once. It installs an exact **12:00 AM IST (`Asia/Kolkata`)** daily trigger plus a **two-hour watchdog**. The watchdog skips successful shows, reruns failed jobs only, and dispatches a single show when its current-day result is missing.
2. **Option B — cron-job.org (100% Free Web Cron)**:
   - Create a free job at [cron-job.org](https://cron-job.org) set to **00:00 Asia/Kolkata (12:00 AM IST)**.
   - Method: `POST` to `https://api.github.com/repos/<OWNER>/<REPO>/actions/workflows/recap.yml/dispatches`
   - Headers: `Authorization: Bearer <YOUR_GITHUB_PAT>`, `Accept: application/vnd.github+json`
   - Body: `{"ref":"main","inputs":{"only_show":"all","test_mode":"false","upload":"true","publish_now":"false"}}`

## Retry, Watchdog & Zero-Duplicate Protection
1. **In-Job Log Capture & Auto-Retry (`recap.yml` & `main.py`)**:
   - Every show job streams its logs into `state/<show>_status.json`. If Attempt 1 fails, it cleans up temp files, waits 45 seconds, and retries once automatically inside the same run.
2. **Google Apps Script Watchdog (`scheduler/google_apps_script.gs`)**:
   - The watchdog checks current-day show state every two hours, skips successful shows, reruns only failed jobs, and dispatches one missing show at a time.
3. **Facebook duplicate protection**:
   - The bot records the source video ID and episode number in `state/<show>.json`, and records the Facebook Page media ID and publish status in `state/<show>_publishing.json`.
   - A Facebook success is never retried. Definite failures may be retried; uncertain or abandoned in-progress attempts require checking the Page first to avoid duplicate posts.

## Facebook Page publishing

The workflow uploads the landscape MP4 (`output/<show>_<source-video-id>.mp4`) and generated description to the configured Page as a scheduled video for the table's slot. Facebook publishing is enabled in the workflow; set the manual Actions `upload` input to `false` for a render-only run, or `publish_now` to `true` to bypass scheduling.

### Architecture and outputs

The pipeline analyzes an episode once, synthesizes narration once, and generates illustrations once. YouTube is used only to discover and fetch the source episode; no YouTube upload credentials are used.

`recap/facebook.py` uploads the local MP4 directly to the configured Page's `/videos` endpoint using the Page ID and Page access token. Scheduled uploads use Meta's `published=false` and `scheduled_publish_time` fields. If a scheduled slot has passed or is less than 10 minutes away, the next day's slot is selected. It does not need an app ID, a separate user token, or a public video URL.

Each Facebook publish, including its scheduled time, is recorded in `state/<show>_publishing.json`, separately from episode-processing state. Successful schedules are skipped on retries. Definite failures are eligible for retry on a later workflow run. Timed-out publishing requests and abandoned `in_progress` attempts are marked unresolved and are **not** blindly retried, because Meta may already have accepted the video. Workflow-level concurrency prevents overlapping batches.

The publisher follows Meta's official [Facebook Page video publishing documentation](https://developers.facebook.com/documentation/video-api/guides/publishing). The Graph API version defaults to `v26.0`; verify Meta's current docs and changelog before upgrading.

### Episode-aware thumbnail artwork

For each episode, the bot asks Gemini to describe the source video's public YouTube thumbnail and uses only its broad composition and color balance as guidance. It generates fresh episode art from DeepAI's public image-generator page first using Playwright and Chromium, then falls back to Cloudflare Workers AI FLUX.1-schnell, the Hugging Face FLUX Space, and Pollinations. The bot applies its existing Hindi title, show, and episode overlays to the 1280 × 720 thumbnail. If generation for a scene fails but another scene has generated art, it reuses the nearest available illustration; title cards are used only when all providers fail for the entire episode.

DeepAI generation uses the page's normal prompt and Generate controls; it does not call the DeepAI API or require an API key. The workflow installs Chromium for Playwright. If DeepAI is unavailable, blocked, or rate-limited, it stops DeepAI attempts and continues with the remaining providers without bypassing sign-in, CAPTCHA, or rate-limit protections. `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` are read from GitHub Actions secrets (legacy `CF_ACCOUNT_ID` and `CF_API_TOKEN` names are also accepted). Cloudflare uses Workers AI FLUX.1-schnell. `gradio_client` is installed from `requirements.txt`. `HF_FLUX_SPACE` optionally overrides the public Gradio Space URL; no Hugging Face token is required for the default public Space. Quota/credit limits skip to the next provider; transient errors such as HTTP 503 are retried.

### Software and local configuration

Install Python dependencies and FFmpeg. On Ubuntu/GitHub Actions, FFmpeg and the Noto Devanagari fonts are installed by the workflow. Pillow must have RAQM shaping support for correctly positioned Devanagari marks; the workflow installs its system libraries. On Windows, install FFmpeg and make `ffmpeg` and `ffprobe` available on `PATH`; use a Pillow build with RAQM support and the renderer will look for the Windows Nirmala Devanagari font. A basic Pillow build can fall back to unshaped text, so verify captions before publishing. Use the existing Python dependencies:

```powershell
python -m pip install -r requirements.txt
```

Use `.env.example` as a list of supported environment variables. The application reads values from its process environment and does not automatically load a `.env` file; configure your terminal, IDE, or secret manager accordingly. Any local `.env` is ignored by Git. Do not store real tokens in the example file, source code, or committed state.

### Configure the Facebook Page and Meta tokens

1. Use a Facebook Page whose operator has the Page `CREATE_CONTENT` task. Obtain a Page access token authorized for the Page with the `pages_manage_posts` permission; complete any business verification or app review/Advanced Access steps Meta requires.
2. Obtain the Facebook Page ID and Page access token. The runtime uploader only needs those two values.
3. Store the Page access token as a GitHub Actions **Secret** (or local environment value), never as a repository variable or committed file. The Page ID is an identifier, not an access token. A Meta app secret is not needed by this uploader.
4. Follow Meta's current token-expiration and renewal guidance. Renew/re-authorize tokens through Meta's supported flow before expiry, then update the corresponding secret. If a permission is revoked, resolve it in Meta Business settings and reauthorize; never place tokens in logs or issue reports.

### Environment variables and GitHub Actions settings

| Name | GitHub storage | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | **Secret (required)** | Analyzes the source episode and creates the recap script |
| `FACEBOOK_PAGE_ACCESS_TOKEN` | **Secret (required)** | Publishes the video to the Facebook Page |
| `FACEBOOK_PAGE_ID` | Repository variable or Secret (required) | Destination Facebook Page; a variable is preferred |
| `PUBLISH_NOW` | Workflow input / local environment; default `false` | Publish now instead of scheduling for the show's IST slot |
| `CLOUDFLARE_ACCOUNT_ID` | Secret | Cloudflare Workers AI account for fallback scene and thumbnail generation |
| `CLOUDFLARE_API_TOKEN` | Secret | Cloudflare Workers AI API token for image generation |
| `HF_FLUX_SPACE` | Optional repository variable | FLUX fallback after DeepAI and Cloudflare |
| `FACEBOOK_DESCRIPTION` | Optional repository variable | Overrides the generated Facebook description; `{title}`, `{description}`, `{show}`, `{episode}`, and `{hook}` are supported |
| `META_GRAPH_API_VERSION` | Optional repository variable | Graph API version; defaults to `v26.0` |
| `POLLINATIONS_TOKEN` | Optional secret | Optional image-generation provider token |
| `GITHUB_PAT` | Google Apps Script Script Property (scheduler only) | Dispatches the workflow and checks its status; do not store it in the repository |

### Safe run and preview instructions

- **Local render without publishing:** set `DO_UPLOAD=false` and provide a specific source video ID, then run:

  ```powershell
  $env:SHOW_KEY = "kaisi"
  $env:VIDEO_ID = "REPLACE_WITH_A_SOURCE_VIDEO_ID"
  $env:DO_UPLOAD = "false"
  python recap/main.py
  ```

  This still uses the configured analysis, image, and voice services to render the episode, but it does not publish to Facebook. Preview the MP4 in `output/`.
- **Automated tests:** `python -m unittest discover -s tests -v`. These tests mock Meta APIs and use synthetic FFmpeg audio/video; they do not require credentials or publish content.
- **Read-only Meta token check:** run `recap.yml` manually with `validate_meta_tokens=true`. It checks the Page ID and Page access token without uploading or publishing.
- To schedule, configure the required Page settings/secrets and run the workflow with `upload=true` and `publish_now=false` (the default). Set `publish_now=true` only when you want an immediate Facebook post.

### Partial failures and troubleshooting

Check `state/<show>_publishing.json` for Facebook's status, attempt count, media ID, timestamp, and last error. A `failed` status is eligible for a later retry. For `uncertain` or stale `in_progress`, first inspect the Page and Meta's upload status. If it was published, record its returned media ID and mark Facebook successful; if Meta confirms it was not published, reset the Facebook entry to a definite failed status before retrying. Never clear the entire publishing state just to retry one post.

Common issues include missing Page tasks or permissions, an expired/revoked token (Meta error code 190), and Graph API version changes. Fix the Page/app authorization first; a successful post remains protected from duplicate publication.
