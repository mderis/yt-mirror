# yt-mirror: Glossary

Use these words, with these meanings, in code, UI text, logs, tests and docs. If a new concept appears, add it here first.

| Term | Meaning | In code |
|---|---|---|
| **Channel** | A YouTube channel the user added | `Channel` |
| **Video** | One regular video of a channel. Shorts and live streams are not videos in V1 | `Video` |
| **Catalogue** | The app's stored list of a channel's videos | `catalogue` |
| **Listing** | Reading the channel's video list from YouTube | `list_channel` |
| **Check** | One refresh of a channel's catalogue: listing plus everything that follows from it. A check is a quick check or a full check (R-CH-12) | `check` |
| **Quick check** | A check that reads the channel's video list from the newest video and stops at a full page of videos it already knows. It finds new videos and never marks one as removed | `CheckKind.QUICK` |
| **Full check** | A check that reads the whole video list. Only a full check counts towards "removed from YouTube" | `CheckKind.FULL` |
| **First listing** | The first full check of a channel, which fills its catalogue (R-CH-11) | `first_listed_at` |
| **Mirror** (verb) | Download a video so that a correct file exists for it | `mirror`, job kind `download` |
| **Auto-mirror** | Per-channel option: mirror every eligible video now and after each check | `auto_mirror` |
| **Synced** | The video has a verified local file with correct metadata and dates | status `synced` |
| **Kept copy** | A video file the Trash refused, moved into the channel folder under a visible name, `<title> (kept copy).mkv`. The app no longer treats it as the video and leaves it to the user (R-QA-09, D-097) | `OldCopy`, table `old_copies` |
| **Not downloaded** | The video has no local file and is not queued | status `not_downloaded` |
| **Queued** | Waiting for a download slot | status `queued` |
| **Downloading** | Video or audio data is being transferred | status `downloading` |
| **Processing** | Merging, embedding metadata, verifying, setting dates | status `processing` |
| **Failed** | The last attempt ended with an error | status `failed` |
| **File missing** | The video was synced, but its file is no longer where it should be | status `file_missing` |
| **Excluded** | The user (or a rule) decided this video must never be mirrored | flag `excluded` |
| **Restore** | Undo an exclusion | `restore` |
| **Auto-exclude rule** | A per-channel rule that excludes matching videos | `ExcludeRule` |
| **Exception** | A video the user protected from auto-exclude rules | `exclude_exception` |
| **New** | First seen in a check after the channel's first listing, and still relevant (R-CH-15) | derived `is_new` |
| **Removed from YouTube** | No longer listed on the channel after two consecutive successful full checks | flag `gone` |
| **Published time** | The moment the video became public on YouTube | `published_at` |
| **Exact date / approximate date** | Whether the published time is known to the second or only roughly | `published_exact` |
| **Exact-date fetch** | The background work that gets the exact dates of videos with approximate ones: with the API key from the YouTube API, without it by one lookup per video (R-DT-05) | `DatesService` |
| **Lookup** | One request for the full facts of one video, through yt-dlp. A lookup of the exact-date fetch and the metadata lookup of a download are the requests that can bring YouTube's "not a bot" check | `exact_date`, the first step of `download` |
| **Lookup budget** | How many lookups an hour the app allows itself, shared by the exact-date fetch and the downloads: 300, halved after a "not a bot" check (R-DT-06, D-084) | `LookupBudget` |
| **Started by hand** | A download the user asked for: Mirror, Mirror first, Retry, Mirror again, Mirror everything missing, the bulk bar, a re-download. Only the first 20 downloads of one action count. Never held back by the lookup budget (R-DT-06, D-090) | `by_hand` |
| **Automatic download** | A download the app starts by itself: auto-mirror, an automatic retry, or one beyond the first 20 of one action. It waits for room in the lookup budget (R-DT-06, D-090) | `by_hand` false |
| **Paced** | An automatic download that waits for room in the lookup budget. Its row says "Waiting · paced to protect your access to YouTube" and when it may start (D-090) | `held` |
| **API key** | The optional, free key of the YouTube Data API that the user can enter. Kept in `data/youtube-api-key`, never in the database (R-DT-12, D-085) | `ApiKeyStore` |
| **Waiting / updating / unavailable** | The three states of an approximate date (R-DT-13): not fetched yet, being fetched, fetching failed or is held back | `DateState` |
| **Check by itself** | A check the app starts without the user: on open, on selection, on the interval, a retry, or a full check (R-CH-20 to R-CH-26) | `Scheduler`, trigger `schedule` |
| **Date precision** | The unit YouTube gave an approximate date in: day, week, month or year. It tells the range the real date lies in (R-DT-04) | `published_precision` |
| **Library** | The default parent folder for channel folders | `library` |
| **Channel folder** | The folder that holds one channel's video files | `folder` |
| **Hidden folder** | The `.yt-mirror` subfolder of a channel folder with metadata, thumbnails and temp files | `HIDDEN_DIR` |
| **Adopt** | Link existing files in a folder to a channel's videos | `adoption` |
| **Keep as is / Fix in place / Re-download** | The three adopt actions (R-AD-05) | `AdoptAction` |
| **Repair metadata** | Rewrite metadata, thumbnail and subtitles into an existing file | job kind `repair_metadata` |
| **Repair dates** | Set file dates back to the published time | `repair_dates` |
| **Queue** | The ordered list of jobs | `queue` |
| **Job** | One unit of work on one video. Has a job ID used in all logs | `Job` |
| **Quality** | The target video height, or "Best available" | `Quality` |
| **Disk space guard** | Pauses the queue when free space is below a threshold | `disk_guard` |
| **Tool** | An external program the app manages: yt-dlp, ffmpeg, Deno, Python | `toolchain` |
| **Tool source** | One place a downloaded tool can come from, with its own pinned version, address and checksum. A tool can have a second source (R-IN-03) | `ToolSource` |
| **First-run screen** | The screen that shows the tools the app needs and downloads the missing ones (R-IN-03) | `setup` |
| **Activity log** | The user-facing history of what the app did | `activity` |
| **Debug log** | Structured logs for developers and agents | `data/logs` |
| **Debug report** | The exported bundle for bug reports | `diagnostics` |
| **Banner** | A persistent message at the top of the window about an app-wide condition | `Banner` |
| **Toast** | A short confirmation that disappears | `Toast` |
| **Install kind** | How this copy was installed: `clone` or `archive` | `install_kind` |
| **App bundle** | The macOS application folder (`yt-mirror.app`) built locally on the user's Mac, which gives the running app its name and icon (R-NA-02) | `yt-mirror.app` |
| **Quit path** | The one way out of the app that every way of quitting ends in: a decision whether the app may quit now, and the shutdown work, which runs once (R-PL-13, R-NA-06) | `before_quit` |
| **Menu bar** | The macOS menu bar of the app with its menus and shortcuts (R-NA-03) | `menus` |
| **Theme center** | The one folder that holds every visual value: tokens, Tailwind preset, fonts, brand icon (R-TH-01) | `frontend/src/design/` |
| **Token** | A named visual value, stored as a CSS variable and named after its purpose (R-TH-02, R-TH-03) | `--ytm-*` |
| **Theme** | One block of token values, for example light or dark (R-TH-04) | `data-theme` |

Words to avoid: "sync" as a verb for downloading (use "mirror"), "downloaded" as a status (use "synced"), "deleted" for videos gone from YouTube (use "removed from YouTube"), "blacklist" or "ignore" (use "exclude"), "import" for existing files (use "adopt").
