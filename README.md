# SKY TV

## SkyTVPlayer movie and TV database

Live EPG and VOD refreshes run independently. The scheduled **2 - Refresh live
EPG** workflow updates channels, schedules, logos, and live metadata. Run
**Refresh VOD catalogs** from GitHub Actions when movies, series, categories,
languages, or release metadata need refreshing. VOD also runs daily at 4:47 a.m.
America/New_York time. Both workflows support manual runs.

Each refresh publishes alongside the other component's last validated snapshot.
Builds can overlap; composition and deployment share one lock. The app index's
live-guide hashes are refreshed during composition while the original live and
VOD generation timestamps remain intact. An invalid component cannot replace
the current site. See [independent publication](docs/INDEPENDENT_PUBLICATION.md)
for recovery and matching-cache behavior.

After each publish the files of the apps are also copied to
[one release](https://github.com/sky2135/skytv-epg/releases/tag/app-files),
because GitHub limits the downloads of a website, not those of a release. See
[the files of the apps on the release page](docs/APP_RELEASE_FILES.md).

Native guides for servers 2 and 3 retry temporary failures with longer waits
and honor provider retry deadlines. A last working guide is encrypted before
being cached. During an outage, it can supply only exact channel IDs with
programme times still valid near the build time, and expires after 36 hours.
Expired or missing schedules use the existing disclosed channel placeholders;
cached reuse and provider outages remain visible in health reports.

TiviMate compatibility links are rebuilt from the current authenticated provider
inventory. Exact playlist IDs and names are exported only after confirming the
same server, stream and channel identity. A shared ID is used only when every
provider stream carrying it resolves to the same schedule. Conflicting or unsafe
attributes are reported without replacing another channel's guide.

Server 1 has reviewed EPGShare connections for the UK Sky Sports lineup. These
reuse the existing one-pass schedule selection and require a current or upcoming
programme within six hours plus current provider identity confirmation. Explicit
exclusions, manual mappings and identity quarantines remain protected. The private
Sheet snapshot stays unchanged; applied runtime connections are disclosed in build
provenance. Server 1 never reads provider programme schedules.

Placeholder channels whose name carries a market prefix (`FRA | France 4 HD`,
`Eg| Nile Life`, `DSTV: KASS TV`) get the EPGShare schedule with the same
whole channel name in that market's feed (`France.4.fr`, `Nile.Life.ae`,
`[266].KASS.TV.ke`). Only picture-quality words and bracketed notes are
ignored; `+1`, numbers and regional editions stay part of the name. The same
current-and-upcoming programme gate applies, and reviewer choices, quarantines
and event slots are never changed. This is a build-time projection; the
private Sheet is not edited.

Provider lists do not share one set of labels: `MY` is Malayalam on one server
and Malaysia on another. `scripts/provider_list_profile.py` learns each list's
own codes and categories from the channels behind them, then connects a channel
to the guide with the same whole name in its own country. An automatic guide
that belongs to another country (`TR | DISNEY CHANNEL` on India's schedule) is
replaced by the right one, or by a placeholder. Canada's and Australia's
stations, worldwide channels such as Euronews, and what counts as another
country's guide are described in
[which guide a channel gets](docs/GUIDE_CONNECTIONS.md). To see how the engine
reads a list it has never met, without touching the Sheet or the site, run
`python3 scripts/read_provider_list.py --guide-catalog epg_ripper_ALL_SOURCES1.txt --list new_provider.m3u --out refined.csv`.

`scripts/playlist_guide.py` makes the whole guide of such a list, for TiviMate and
for the app, from a store of every listing that `scripts/guide_store.py` fills
once. See [the guide of any playlist](docs/ANY_PLAYLIST.md).
`scripts/playlist_titles.py` does the same for its
[movies and shows](docs/ANY_PLAYLIST_TITLES.md).

Channels named after a single game get their guide from that name, and a stream
whose name changes starts again as a new channel. See
[docs/EVENT_CHANNEL_NAMES.md](docs/EVENT_CHANNEL_NAMES.md).

Each server also publishes `EPG/server_X_live_sports.json`, a small list of the
sports events in its guide from three hours before the build to 30 hours after
it. Games are merged across channels and list every stream that carries them,
so the app can fill its Home "Live now" row without scanning the whole guide.
Replays, highlights and studio shows are excluded. See
[the live sports feed](docs/LIVE_SPORTS_FEED.md).

Some sources list their programmes at the wrong time. Every build corrects
them, or shows a placeholder where the right time can't be proven. See
[sources at the wrong time](docs/SOURCE_CLOCKS.md).

A channel whose guide is empty, ends within hours or belongs to another channel
is repaired in the build, for every provider by the same rules. See
[channels with an empty, short or wrong guide](docs/GUIDE_REPAIRS.md).

Each server publishes a `server_X_guide_link_health.json` summary and a companion
CSV in `reports/server_X/`. Reports distinguish real schedules, placeholders,
expired data and exact-ID conflicts. Omitted private rows contribute aggregate
counts only; their identities are excluded from public reports. These checks use
the builder's existing schedule statistics rather than downloading or parsing the
guide again.

Empty programme details can be filled from TVmaze's public schedule for UK,
US, Canadian and Indian channels. A programme is filled only when its channel
matches exactly one same-country TVmaze network, its start is within five
minutes of the TVmaze airing, and its title equals the show name, identifying
exactly one episode. Only empty episode titles, season/episode numbers,
descriptions, images, genres and air dates are filled; source data is never
replaced and channel-derived placeholders are skipped. Filled programmes carry
a TVmaze attribution under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
A TVmaze outage only skips this step. See
[live programme JSON v2](docs/LIVE_PROGRAMME_V2.md#tvmaze-programme-details).

**Recover unavailable native EPG** checks affected sources every two hours and
requests a live refresh after genuine current and upcoming schedules return.
It skips another refresh when one is already active or recently started.
The same job requests a refresh when the guide source has written a newer file
than the published guide was built from
([why](docs/PROVIDER_RECOVERY.md#a-newer-file-at-the-guide-source)).
**Diagnose provider transport**, in `native_epg` mode, checks servers 2 and 3
without publishing anything. A first valid source fetch seeds the private cache.

Movie and TV catalogs cover all three servers, with optional cached TMDB
metadata, provider episode IDs, and small Home feeds in `public/skytvplayer/`.
Movies and series use verified gzip shards so Android can load Home without
scanning the provider's full VOD library.

See [the SkyTVPlayer integration guide](docs/SKYTVPLAYER_CATALOG.md) for the
file contract, requested shelf order, TMDB secret setup, and Android reader
requirements. Continue Watching and Up Next use private app watch progress.
