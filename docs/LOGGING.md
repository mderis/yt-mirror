# yt-mirror V1: Logging and Debugging

Goal: a person or an AI agent who was not there must be able to answer "what happened to this video and why" from the logs and the database alone.

There are three records, each for a different reader:

| Record | Reader | Where |
|---|---|---|
| Activity log | The user | Database table `activity`, shown in the app |
| Debug log | Developers and agents | `data/logs/*.jsonl` |
| Status history | Developers and agents | Database table `video_events` |

They are linked by `job_id`, `video_id` and `channel_id`.

## 1. Debug log format

One JSON object per line, UTF-8, in `data/logs/yt-mirror-YYYY-MM-DD.jsonl`. A new file starts each day (UTC). Files older than 14 days are deleted at start.

Required fields on every line:

| Field | Example | Notes |
|---|---|---|
| `ts` | `2026-11-13T09:28:04.512Z` | UTC, millisecond precision |
| `level` | `info` | `debug`, `info`, `warning`, `error` |
| `event` | `download.finished` | Stable name from the catalogue below |
| `component` | `services.downloader` | Python module path below `ytmirror` |
| `msg` | `Download finished` | Short human sentence |
| `run_id` | `01JCD...` | New ULID at every app start |

Context fields, present when they apply: `channel_id`, `video_id`, `job_id`, `error_code`, `duration_ms`, `attempt`.
Any other data goes in named fields, never inside `msg`. Example:

```json
{"ts":"2026-11-13T09:28:04.512Z","level":"info","event":"download.finished","component":"services.downloader","msg":"Download finished","run_id":"01JCD0","channel_id":"UCabc","video_id":"a1B2c3D4e5F","job_id":"01JCD1","height":1080,"file_size":431821004,"duration_ms":74210}
```

Rules:
1. Event names are `area.action` in lower case and never change once released. New events are added to the catalogue in this file in the same commit.
2. Log at the boundary of every use case: one line when it starts, one when it ends (with `duration_ms`), one for every decision that changes what happens next (retry, skip, fallback).
3. Log every external call (YouTube, API, GitHub, ffmpeg) at `debug` with its duration and outcome.
4. Never log secrets. The API key and the session token are redacted by a processor that runs on every line. So is the value of `YTM_YOUTUBE_API_KEY` when it is set.
5. `error` means a requirement was not met and someone should look. Expected failures (a members-only video) are `warning`.
6. Exceptions are logged once, where they are handled, with `exc_info` and the mapped `error_code`.
7. The console shows the same events in a readable one-line form.

Levels by setting: "Normal" writes `info` and above. "Verbose" writes `debug` and above. `./start --debug` forces Verbose for one run. Lines from libraries (`app.external_log`) are written from `warning` at Normal and from `info` at Verbose.

## 2. Per-job logs

Each job writes the complete output of yt-dlp and ffmpeg to `data/logs/jobs/<job_id>.log`. Kept: the log of the latest failed attempt of a video for as long as that video is failed, however old; any other failed job's log for 14 days after its video stopped being failed; and the logs of the 50 newest other jobs. The clean-up runs at every start and deletes only files of that folder whose names are a ULID and `.log`, never anything else (R-LG-01). The error details dialog and `GET /api/jobs/{id}/log` read this file.

## 3. Event catalogue (initial)

| Area | Events |
|---|---|
| app | `app.started`, `app.stopping`, `app.child_stopped` (at quit, a tool the app started, such as ffmpeg, was stopped, with `pid` and whether it had to be `killed`), `app.crashed`, `app.config` (paths, versions, install kind), `app.quit_held` (a quit waits for the question because downloads run, with `downloading`, R-QU-12), `app.quit_confirmed` (the user chose "Quit" in that question), `app.quit_passed` (a quit is not held, with `reason`: `signal` for Ctrl+C and a termination signal, `session_end` for a logout, a restart or a shutdown, R-NA-06), `app.external_log` (a line written by a library such as uvicorn or Alembic. Its text is in `msg`, its logger name in `component`) |
| toolchain | `tool.check`, `tool.install.started`, `tool.install.finished`, `tool.install.failed`, `ytdlp.update.finished` |
| channel | `channel.added`, `channel.removed` (with `files_trashed` and `files_left`, the files macOS refused to move to the Trash, R-CH-32), `channel.file_written` (the channel file of a folder was written, R-FI-05), `channel.file_failed` (it could not be written, with `error_code`; a channel file that could not go to the Trash is a `file.trash_failed`), `channel.file_unreadable` (a channel file that cannot be read, cannot be understood or comes from a newer version; it is left as it is), `channel.folder_missing` (the channel folder is gone from a connected drive: "Folder not found", its videos keep their status, D-087), `channel.folder_found` (it is there again), `channel.paused`, `channel.resumed`, `channel.folder_moved`, `channel.count_unavailable` (the preview of a channel has no video count, with the reason, R-CH-03), `channel.count_differs` (the first listing found another number of videos than the preview showed) |
| check | `check.started`, `check.finished` (counts: new, updated, gone, returned, read, renamed, missing), `check.failed`, `check.cancelled`, `check.retry_scheduled`, `check.video_of_other_channel` (a listed video belongs to another channel and stays there, with `video_id` and `owner_channel_id`, R-CH-17). Each carries `kind`: `quick` or `full` (R-CH-12). `check.started` also carries `first_listing` and `trigger`, what started the check: `button` ("Check now" on the channel page), `menu` ("Check now" or "Full check" in the channel menu), `check_all`, `retry` ("Try again", or work taken up when YouTube is asked again), `add` (the first listing of a new channel), `app_start` (a first listing taken up at start), `resume` (a paused channel that was never listed was resumed), `schedule` (automatic checks, from M4) or `api` (a request that names none). A full check that takes the place of a waiting quick one keeps its own trigger (R-CH-24) |
| scheduler | `scheduler.check_all` (all channels are checked by themselves, with `reason` `open` or `interval` and the number of `channels`, R-CH-20, R-CH-22), `scheduler.selected` (a channel selected more than 5 minutes after its last check is checked, R-CH-21), `scheduler.retry` (a failed check is tried again, with `retry`, the count since the last success, and the `error_code` of the failure, R-CH-25), `scheduler.full_check` (a full check runs by itself, with `days`, R-CH-26), `scheduler.skipped` (a check by itself could not be put in line: its channel was removed or paused), `scheduler.failed` (an unexpected fault, with its stack trace; the scheduler goes on) |
| youtube | `youtube.paused` (YouTube answered with its "not a bot" check, with `request`: the kind of request that was refused, and the length of the pause, R-ER-05), `youtube.resumed`, `youtube.lookup_again` (a download read the metadata of its video again, because YouTube refused its stream links or, as a safety net, it was older than 5 minutes; counted in the budget, D-089), `youtube.budget_unreadable`, `youtube.budget_unsaved` (the budget kept in `app_meta` could not be read or written; the app goes on with what it has), `youtube.lookups.hour` (the lookups of one clock hour that can bring the check, R-DT-06, D-084: `exact_date` and `download` counts, `bot_checks`, the `limit` of the hour and its `hour_start`; logged when the hour is over, or at quit for the hour that is open, and only for an hour with lookups or a check) |
| image | `image.cache.finished` (pictures of a channel were cached: stored, failed, left, R-CH-16) |
| dates | `dates.fetched` (debug: the exact-date fetch found the exact time of a video, with `video_id`), `dates.fetch.batch` (the YouTube API gave exact dates: `asked`, `stored`, `left_out`, D-082, D-083), `dates.fetch.backoff` (the fetch waits after a failure that concerns every video, with `error_code`, `source` `api` or `lookup` and `pause_s`; RATE_LIMITED starts 15 minutes doubling up to 6 hours, R-DT-06), `dates.lookup_failed` (the lookup of one video failed, with `video_id`, `error_code`, `attempts` and `next_try_at`, R-DT-13), `dates.source_fell_back` (the API key is refused or out of quota; the fetch goes on without it, with `error_code` and `until`, R-DT-12), `dates.fetch.failed` (an unexpected fault of the fetch, with its stack trace; it goes on), `dates.applied`, `dates.repaired` (the dates of a synced file differed and were set again, with the `created` and `modified` dates found, R-DT-09), `dates.repair.finished` (a repair of a channel changed something: `checked`, `repaired`, `failed`), `dates.repair.failed` (the renames and the date repair after a check failed, for example on a drive that was unplugged; the check stays stored and they are tried at the next one), `dates.verify_failed` |
| apikey | `apikey.saved`, `apikey.removed`, `apikey.tested` (with `works`, `saved` and the `error_code` of a key that failed), `apikey.leftover_kept` (a hidden copy of a key that an interrupted save left could not be deleted at the start), `apikey.unreadable` (warning, once per start or save: a key is saved but cannot be read; the fetch goes on without it, R-DT-12). The key itself is never in a line: it is a secret of the logs from the moment it is read, saved or tested (R-LG-07) |
| automirror | `automirror.turned_on`, `automirror.turned_off` (the toggle of a channel, R-MI-02), `automirror.answered` (the answer to the question before a large start, with `answer`: `mirror_all`, `only_new` or `turn_off`, D-095), `automirror.failed` (auto-mirror could not look at a channel; a check is never failed by it) |
| queue | `queue.missing_held` (more files of an auto-mirror channel are missing than it downloads again by itself, with `missing`; it asks first, D-092), `queue.enqueued` (with `by_hand`: whether the job was started by hand, D-090), `queue.paused` and `queue.resumed` (with `reason`: `user` for pause all and resume all, R-QU-02; `folder` with `channel_id` when the folder of a channel cannot be reached and when it is back, R-QU-11; `disk` when the guard's pause ends or the user resumes anyway, R-QU-10), `queue.speed_limit` (the limit of all downloads changed, with `mbps`, R-QU-03), `queue.reordered` (waiting jobs got new places, with `moved`: by drag and drop or "Mirror first"), `queue.held` (automatic downloads wait for room in the lookup budget, with how many are `paced` and the `next_start`, D-090; logged when the paced downloads or their times change), `queue.disk_guard` (too little free space paused the queue, with `disk`, `free_bytes`, `limit_bytes`, and `full` when a write failed for lack of space, R-QU-10) |
| download | `download.started`, `download.stage`, `download.retry` (the subtitles failed and the video is downloaded again without them, R-MD-04, YouTube's "not a bot" check holds the download back, R-ER-05, or, with `reason` `transient`, a failure that passes puts it back in line to be tried again by itself, with `error_code`, `attempt` and `delay_s`, R-QU-07), `download.finished`, `download.failed`, `download.cancelled` (a cancel before a file was written ends the job at once and says so; with `reason` "removed from YouTube" when a waiting download did not start because a check found its video removed, R-CH-14), `download.side_file_failed` (a side file of a synced video, its info JSON or a thumbnail, could not be written; the video stays synced and the file is written later, with `file`), `download.side_file_written` (a side file that waited was written), `download.tell_failed` (the interface could not be told about a video that was just stored as synced; the file stays, R-QA-06), `download.temp_left` (the temp folder of a download that ended could not be removed, with `error_code`; the job ends as it would, and the next start sweeps the folder, R-FI-03; or a finished video file in it could neither go to the Trash nor be kept as an old copy, so the folder stays with it, R-QA-09), `download.temp_swept` (the temp folder of a job that is no longer active was removed, at start or when a channel folder can be reached again, R-QA-06), `download.stopped` (running downloads stop and go back in line with their partial files, with `reason`: `quit`, `paused` or `interrupted` for a job a crash left running, D-091), `download.replaced` (a re-download put its new file in place and moved the old one to the Trash, with `way`: `swap`, or `move` on a volume that cannot swap; or a cut-off re-download was undone or finished later, R-QL-06, D-093), `download.resumed` (a stopped download runs again and continues from its partial files, with its `formats`, or starts over when it was stopped while its file was processed, R-QU-05), `download.side_file_skipped` (a file of that name is next to the video, so the thumbnail is not put there). Every line of a download carries its `job_id` (R-LG-02), and the whole output of yt-dlp and ffmpeg goes into the log of the job |
| ffprobe | `ffprobe.ran` (debug: ffprobe read a file, with its exit code) |
| log | `log.jobs_deleted` (the clean-up at start deleted logs of jobs, with their count) |
| file | `file.renamed` (a synced file took the new title of its video, with `old` and `new`, or a rename the app's end interrupted was completed, R-FN-06; until the activity log of M7 this line is the record of a rename), `file.rename_failed` (with `error_code`; the file keeps its name and is tried at the next check), `file.move_failed` (the thumbnail next to a renamed video could not follow it), `file.moved`, `file.trashed`, `file.missing` (a synced file is not in its folder at a check or when its channel was opened: the video is "File missing", R-MI-06), `file.returned` (the file of a "File missing" video is back under its name with its video ID inside, for example after "Put Back": synced again), `file.unchecked` (the files of a channel were not checked because its drive is not connected or its folder could not be listed, R-QU-11; or an interrupted rename waits because its new file could not be read, and is tried again at the next check, R-FN-06), `file.unreachable` (the folder of a file an interrupted download placed is not there, for example on a drive that is not connected; its marker stays and a later start cleans up), `file.kept` (a file of a removed channel leads out of its folder through a symlink and is not moved to the Trash, R-CH-32, or a file has the name of an interrupted download, or of a video of a removed channel, but another video ID inside, R-QA-06, R-CH-32, or the video ID inside a file of a removed channel could not be read; with `reason` for a removed channel: `another_video` or `not_checked`; or, at level error, a video file the Trash refused could not be moved into view either and stays in its temp folder, with `file` and `reason`, R-QA-09; or the old file of a cut-off re-download is no longer there; or the empty file an interrupted rename left could not be removed), `file.move_back_failed` (a file of a download that failed after its move into the channel folder could not be moved back to the temp folder; its marker stays, and the next job of the video or the next start cleans it up, R-QA-06), `file.trash_failed` (a file of a removed channel, or of a download that a quit interrupted, could not be moved to the Trash, with `error_code`; the app goes on; or a finished video file of a temp folder, an old file of a re-download included, could not go to the Trash and is kept as an old copy, R-QA-09), `file.old_copy` (a video file the Trash refused was moved into the channel folder under a visible name, `<title> (old copy).mkv`, with `file` and `channel_id`; the channel's page names it, D-097) |
| exclude | `exclude.manual`, `exclude.rule`, `exclude.restored` |
| adopt | `adopt.scan`, `adopt.matched`, `adopt.ambiguous`, `adopt.fixed`, `adopt.failed` |
| update | `update.available`, `update.started`, `update.backup`, `update.migrated`, `update.finished`, `update.rolled_back` |
| db | `db.backup` (the database was copied before its migrations, with `file` and `version`, R-QA-07), `db.migration.started`, `db.migration.finished`, `db.unreadable` (the database file cannot be read at start), `db.migration.failed` (with the `step` that failed, `backup`, `migration` or `restore`, its `error_code`, the `backup`, and `restored` when the copy had to be put back; the app does not start) |
| api | `api.request` (debug), `api.error` |
| ui | `ui.error` (forwarded from the frontend) |
| menu | `menu.command` (a command was chosen in the menu bar and passed on to the interface, with `command`, D-094) |

## 4. Error codes

Defined once in `backend/ytmirror/core/errors.py`. Each code has: a name, whether it is permanent or transient, and a key for its user-facing text (what happened, what the app does, what the user can do).

| Code | Kind | Meaning |
|---|---|---|
| `NETWORK_UNREACHABLE` | transient | No connection to YouTube |
| `RATE_LIMITED` | transient | YouTube asked us to slow down |
| `BOT_CHECK` | transient | YouTube refused the request with its check "Sign in to confirm you're not a bot". It depends on the network address the request comes from. The whole app pauses what it asks of YouTube by itself (R-ER-05). Never shown once per video |
| `YOUTUBE_CHANGED` | transient | Extraction failed in a way that suggests yt-dlp is outdated. Triggers the yt-dlp update offer (R-UP-06) |
| `VIDEO_PRIVATE` | permanent | |
| `VIDEO_REMOVED` | permanent | |
| `MEMBERS_ONLY` | permanent | |
| `AGE_RESTRICTED` | permanent | Needs sign-in, not supported in V1 |
| `GEO_BLOCKED` | permanent | |
| `NOT_YET_AVAILABLE` | transient | Premiere or scheduled video not public yet. Retried after its start time |
| `NO_FORMATS` | permanent | Nothing downloadable was offered |
| `DISK_FULL` | transient | Write failed for lack of space |
| `DISK_GUARD` | transient | Paused by the free space threshold |
| `FOLDER_UNAVAILABLE` | transient | Library or channel folder not reachable |
| `PERMISSION_DENIED` | permanent | macOS denied access to the folder |
| `FFMPEG_FAILED` | transient | Merge or embed step failed |
| `VERIFY_FAILED` | transient | The finished file did not pass verification |
| `DATES_NOT_APPLIED` | transient | File dates could not be set or verified |
| `CHANNEL_BUSY` | transient | A removal found a download or a check of the channel still running after its wait. The channel and its files stay; its waiting checks were dropped and, once no check ran, its downloads were cancelled (R-CH-32) |
| `DB_UNREADABLE` | permanent | At start the database file cannot be read, or a copy could not be put back after a failed update: the file itself may be damaged. The app does not start and names the backup if there is one (R-QA-07) |
| `DB_UPGRADE_FAILED` | permanent | A migration failed at start. The database is left as it was, a backup was made before, and the app does not start (R-QA-07) |
| `TOOL_MISSING` | transient | ffmpeg, Deno or yt-dlp is not usable |
| `CHANNEL_NOT_FOUND` | permanent | |
| `INVALID_CHANNEL_INPUT` | permanent | What the user pasted is not a channel |
| `UNAUTHORIZED` | permanent | A request to the local API came without the session token, or with a wrong one |
| `ORIGIN_REJECTED` | permanent | A request to the local server came from another website or was addressed to another host (R-PL-04) |
| `NOT_FOUND` | permanent | There is nothing at the requested address of the local server |
| `INVALID_REQUEST` | permanent | A request to the local API is malformed |
| `LOCAL_SERVER_UNREACHABLE` | transient | The window cannot reach the app's own local server (R-ER-04). This code is raised by the window, never sent by the server |
| `API_KEY_INVALID`, `API_QUOTA_EXCEEDED` | transient | The YouTube API refused the key, or its daily quota is used up. The app does without the key, without an error dialog; the key setting and a notice by the exact-date progress say so, with until when (R-DT-12) |
| `FILE_MISSING` | permanent | The file of a synced video is not in its folder: deleted, moved or renamed by the user. The video is "File missing" (R-MI-06); Play and Show in Finder say so |
| `API_KEY_UNREADABLE` | transient | A key is saved in `data/youtube-api-key` but cannot be read, or cannot be written. The exact-date fetch goes on without it; the app logs a warning once, and the key setting says "Key saved but cannot be read" (R-DT-12, D-085) |
| `UPDATE_FAILED`, `MIGRATION_FAILED`, `CHECKSUM_MISMATCH` | transient | |
| `INTERNAL` | transient | Anything unclassified. Always logged at `error` with a stack trace |

An unclassified yt-dlp error must be logged with its full original text so the classification can be extended.

## 5. Tools for debugging

| Tool | What it does |
|---|---|
| Settings, "Export debug report" | A zip with the last 3 days of logs, failed job logs, settings (redacted), `app.config`, tool versions, schema version, macOS version, and counts of channels and videos by status |
| Settings, "Run health check" and `./start --doctor` | Checks tools, folders, permissions, free space, database integrity, network reachability. Prints pass or fail per item with the fix |
| `./start --debug` | Verbose logging and the browser developer tools enabled in the window |
| `YTM_FAKE_YOUTUBE=<dir> ./start` | Runs the app against recorded data, to reproduce a problem without the network |
| `uv run python -m ytmirror.tools.explain <video id>` | Prints the video's row, its status history, its jobs and the matching log lines in time order |

## 6. How to investigate a problem (for agents)

1. Get the `video_id` or `job_id` from the user, the activity log, or the debug report.
2. Run the `explain` tool, or query `video_events` and `jobs` for that ID.
3. Search the debug log for the `job_id`. The lines between `download.started` and `download.failed` tell the story. The `error_code` field gives the classification.
4. Read `data/logs/jobs/<job_id>.log` for the raw yt-dlp and ffmpeg output.
5. Reproduce with the fake YouTube: add a fixture that returns the same failure, write a failing test, then fix.
6. If the code was `INTERNAL`, the fix includes adding a proper error code.
