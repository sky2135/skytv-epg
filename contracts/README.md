# Published data contract

This folder defines the files this repository publishes for its two guide
readers, so a change on one side cannot quietly break the other:

- **SKYtv Android app** reads compact JSON (`EPG/server_X_epg.json.gz` and its
  manifest, metadata and live sports files). JSON is used because it is much
  smaller than XMLTV.
- **TiviMate** reads XMLTV (`epg/server_X_tivimate.xml.gz`). All channels come
  first. The programmes of one channel stand in order of time, but not in one
  piece: channels that share a guide take turns.

Both are written from the same internal guide in one build, and the contract
checks that they agree.

## What is here

| Path | What it is |
| --- | --- |
| `schemas/epg-manifest-v1.schema.json` | Guide manifest the app reads first |
| `schemas/epg-guide-v1.schema.json` | Compact guide: `[start, stop, title]` tuples |
| `schemas/epg-guide-v2.schema.json` | Rich guide with programme objects |
| `schemas/live-metadata-v1.schema.json` | Per-channel facts (categories, languages, safety) |
| `schemas/live-sports-v1.schema.json` | Home "Live now" sports feed |
| `schemas/common.schema.json` | Shared types (server IDs, times, checksums) |
| `channel_groups_cases.json` | Shared examples: which streams are one channel (`docs/CHANNEL_GROUPS.md`) |
| `vod_versions_cases.json` | Shared examples: which titles share a card, which of them it shows, their pictures and names (`docs/VOD_VERSIONS.md`) |
| `samples/server_X/` | Small, readable sample of every file, made by the real builder |

Schemas list only the fields readers rely on and allow extra fields, so adding
a field is always safe. Removing or renaming a required field, or changing its
type, is a breaking change: bump the file's `schemaVersion` and update the app
first.

## Checks

`scripts/check_contracts.py` validates:

1. every file against its schema (programme lists are sampled; a fast loop
   checks every programme's start, stop and title);
2. manifest checksums and sizes against the files they name;
3. compact and rich guides carry the same streams, schedules and programme
   count, matching the manifest's `programmeRows`;
4. every guide stream has a metadata entry;
5. the XMLTV is well formed and every programme names a declared channel;
6. parity: the share of app programmes that also appear in the XMLTV
   (reported, not yet enforced).

```
python scripts/check_contracts.py samples              # the samples here
python scripts/check_contracts.py public --enforce     # a built public/ folder
```

The publish workflow runs it in report mode and publishes the result at
`reports/contract_check.json`. Once real runs are clean it switches to
`--enforce`, so a breaking build cannot replace the live guide.

One part already blocks. The app takes a guide as a whole or not at all: it
skips a programme that has no title or doesn't end after it starts, and when it
then counts fewer than the manifest says, it keeps its old guide.
`scripts/app_guide_check.py` applies the rules of the app's own reader to the
guides of all three servers. `check_publication.sh` runs it when the live guide
is built and again before every publish, and stops both.

`tests/test_contracts.py` covers the checker, and the streaming build
integration test runs it on real builder output.
