# The files of the apps on the release page

GitHub allows a website about 100 GB of downloads a month
([limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)).
For the files of a release it names no limit on size or downloads
([about releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)),
only that nobody may use far more than others. So the apps read their files from
one release with the tag `app-files`, and from the website when that fails.

The website stays complete. TiviMate, released apps up to beta 23 and every
fallback read it.

## The files of the publish before

A publish of the movies and shows gives most of their files new names. An app asks
for `index.json` only every half hour, so until then it looks for files by their old
names. The website keeps both sets as long as it has room. They take up 220 MiB
each (26 December 2026), and at the website's limit no guide goes online any more.
So where the movies and shows would grow over 640 MiB, the older set makes way
(`scripts/app_catalog_closure.py`).

The release does not depend on that. A pack of titles takes along what the pack
before had from its own website and the new website has no longer. These files are
the last ones in the list, and `"older"` in the pack's entry says how many they are.
An app needs no such number: it finds an older file like any other. A pack whose
website files did not change is used again as it is, so the older files outlast the
refreshes of the live guide, up to the next publish of the movies and shows.

Once the older set has made way, apps up to beta 23 and newer ones that can't reach
the release page ask the website for such a file in vain. For half an hour at most
after a publish of the movies and shows they say that a title is not available.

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

Left out are `skytvplayer/title-lists/`, which only the web apps read (a browser
may not fetch anything from a release), and `EPG/server_N_epg_v2.json.gz`, which
no app reads and which websites from before 27 December 2026 may still hold.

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
   Names in the pointer that an app does not know, such as `older`, are to be ignored.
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
