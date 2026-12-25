# The files of the apps on the release page

GitHub allows a website about 100 GB of downloads a month
([limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)).
For the files of a release it names no limit on size or downloads
([about releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)),
only that nobody may use far more than others. So the apps read their files from
one release with the tag `app-files`, and from the website when that fails.

The website stays complete. TiviMate, released apps up to beta 23 and every
fallback read it.

## What makes the release

`app-release.yml` runs after each "2 - Refresh live EPG" and "Refresh VOD
catalogs" that succeeded. `scripts/app_release.py publish` takes the website that
run left behind, packs `skytvplayer/` and `EPG/`, uploads the packs that are new,
reads them back through the public address, and then replaces the pointer. When a
step fails, the pointer before stays, and the next run tries again.

GitHub lets no workflow follow a run that its own token started
([its rule](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow)).
The move to another machine and `native-epg-recovery.yml` start a refresh that
way. Such a refresh asks for the release itself, in the last job of `main.yml`.

It also runs every four hours, makes up for a run that failed, reads the release
as an app does, and fails when it stays more than three hours behind the website.

Left out is only `EPG/server_N_epg_v2.json.gz`, which no app reads.

## How an app reads a file

An app keeps asking for the address on the website, say
`https://sky2135.github.io/skytv-epg/skytvplayer/index.json`. Its path is what
comes after `/skytv-epg/`.

1. **Pointer.** Get
   `https://github.com/sky2135/skytv-epg/releases/download/app-files/app-files.json.gz`.
   GitHub answers with a redirect. As long as the address it leads to has the same
   path as last time (the part before `?`), the pointer did not change.

   ```json
   {"schemaVersion": 1, "siteBuiltAt": "2026-12-25T16:24:43Z", "packs": [
     {"holds": ["EPG/", "skytvplayer/"], "url": "https://…/common.0123456789abcdef.pack",
      "bytes": 4100000, "sha256": "…",
      "files": [["skytvplayer/index.json", 2210, "89abcdef01234567"], …]},
     {"holds": ["skytvplayer/server_1_", "skytvplayer/library/server_1_"], "url": "…",
      "bytes": 158900000, "sha256": "…", "list": {"offset": 158845000, "bytes": 55000}}]}
   ```

2. **Pack.** Of all beginnings in `holds` that the path starts with, the longest
   one names the pack. No other pack has the file.
3. **Place.** `files` lists the pack from its first byte on: path, stored length
   and, unless the name of the file holds it, a checksum. A file starts where the
   one before it ends. With `list`, the same rows stand in the pack itself, at that
   place, as gzip-compressed JSON: `{"files": [["skytvplayer/…", 1234], …]}`.
4. **Part.** Get the address of the pack with `Range: bytes=<first>-<last>`.
   GitHub answers with a redirect to an address that works for about half an hour,
   and that one with `206` and `Content-Range: bytes <first>-<last>/<bytes>`.
5. **Content.** A file whose name ends in `.gz` is stored as it is. Any other one
   is gzip-compressed and has to be unpacked.
6. **Check.** The checksum is the first 16 hexadecimal digits of the SHA-256 of
   the file as the website has it. Names like `server_1_home.<checksum>.json.gz`
   hold it themselves.

When anything differs, is missing or cannot be reached, the app reads the file
from the website, at the address it had asked for.

- A pack never changes. One that was replaced stays for a day, for an app that
  still uses the pointer before.
- A pointer with another `schemaVersion` is not used.
- `url` may lead to any host. The packs can move to other storage without an
  update of the app, as long as the pointer stays where it is.

## To switch it off

Disable the workflow "Put the app files on the release page" under Actions and
delete `app-files.json.gz` on the release page. All apps then read the website.
