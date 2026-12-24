# English subtitle links (OpenSubtitles)

The app can offer English captions without searching, because the guide pre-links
the best English OpenSubtitles file for each published movie and episode.

## How it runs
- `.github/workflows/subtitle-links.yml` (manual only for now; the every-3-hours schedule is commented out until the owner approves; 20-minute budget) reads the
  public catalogue, searches OpenSubtitles by TMDB id (movies) or series TMDB id and
  season (episodes), and keeps results in the `opensubtitles-links-v1-` Actions cache.
  New titles go first (Home titles, then by popularity); found links are re-checked
  after 60 days, misses after 14 days.
- `vod.yml` restores that cache and runs `opensubtitles_links.py publish`. The feed is
  optional: if it fails, it is dropped and the catalogue still publishes.
- Needs the repository secret `OPENSUBTITLES_API_KEY`. Without it the search step skips.

## OpenSubtitles terms (checked 21 Dec 2026, "Terms of use for integrators")
- One API key per application. Pooling several keys or accounts to raise quotas is not allowed.
- Searching is unlimited (free plan: 5 requests per second per IP; we use 4).
- Only downloads are limited, and this job never downloads a subtitle file. Filling a
  cache with downloaded subtitles is not allowed. Downloads happen on the viewer's TV.
- On a free key the app must show "Subtitles provided by OpenSubtitles.com" where
  subtitles are picked.

## Published files (`skytvplayer/subtitles/en/`)
- `index.json`: `schemaVersion`, `generatedAt`, `attribution`, `shardCount` (32),
  `flags` (`hearingImpaired` = 1, `aiTranslated` = 2), counts, and `files.movies` /
  `files.episodes` (file, sha256, compressedBytes, recordCount).
- `movies_NN.json.gz`, where NN = tmdbId % 32 (two digits):
  `{"items": {"<tmdbId>": [fileId, flags]}}`.
- `episodes_NN.json.gz`, where NN = series tmdbId % 32:
  `{"items": {"<seriesTmdbId>": {"<season>": {"<episode>": [fileId, flags]}}}}`.

Choice per title: English, single file, not machine-translated, not forced/foreign-parts
only; then prefer human over AI-translated, non-hearing-impaired over hearing-impaired,
then most downloads. A file id can disappear from OpenSubtitles, so the app should fall
back to its normal search when a download fails.
