# What the guide knows of a show and a service does not

A server lists a show once per language and upload, and knows nothing about the
other entries. So an app sees different pictures for one episode, or none, and
season 6 of a show is missing although it stands in another entry. The guide
reads all lists and settles both.

## Small files for the apps (`skytvplayer/show-extras/`)

Asking the service for the episodes of a show is much quicker than reading a
title list, so apps do that and add these files, 256 of about 14 KB
(`scripts/show_extras.py`). No index is needed: a show is in
`shows_NNN.json.gz`, NNN = `tmdbId` % 256 in three digits.

```json
{"schemaVersion": 1, "file": 222, "shows": {
  "84958": {
    "pictures": {"2": {"1": "d4S2xNIEb0DNUxi3L6p1SDxNiLR.jpg"}},
    "otherwise": {"server_1:series:427": {"2": {"1": ""}}},
    "seasons": {"server_1:series:9022": {"2": "server_1:series:6209"}}}}}
```

Each part can be missing. The feed is optional: an app shows the page at once
and without a file, a show or a part it keeps what the service says. Files carry
no time and change only with a fact. `index.json` holds their checksums for
`check_publication.sh`.

**Picture** of episode `e` of season `s` for the entry with the content ID `c`,
always `https://image.tmdb.org/t/p/w300/<name>`:

1. `otherwise[c][s][e]`, if it is there. Empty means the service's own picture.
   Only entries that number a season in another way are listed.
2. Otherwise `pictures[s][e]`.
3. Otherwise the service's own picture.

**Seasons:** `seasons[c]` names the seasons that the entry `c` lacks and the
entry of the same server and language that has each. An app asks the service for
that entry and adds the season, after its own rules for adult content, parental
control, languages and hidden categories have passed the entry. The season's
episodes stay episodes of the entry that has them, for playing and for progress.

## One set of pictures (`scripts/shared_pictures.py`)

Apps keep a picture by its address, so a second address for the same picture is
a second download. Entries with the same `tmdbId` therefore have the same
artwork, in the title lists too:

- **Poster and background** of a movie or show: the one that most entries of the
  title have on that server, TMDB's before a server's own.
- **Pictures of episodes:** the one that most entries of the show have, on any
  server.

A wrong picture is worse than none, so two entries only share the pictures of a
season that they number alike:

1. The air dates of the episodes they share, or the names of those episodes,
   agree in 9 of 10 cases. Dates may be 3 days apart, because countries differ;
   in a daily show they must be the same day. A date of 1 January only states
   the year, and one day for a whole season is a release day: neither counts.
2. With no dates and names to compare, both have exactly the same episode
   numbers in that season.
3. First dates more than a year apart mean a remake or a wrong ID.
4. An episode whose own date says otherwise keeps its own picture.

A picture that an entry gives to three or more episodes shows the show, not the
episode. It stays where it is until a real one is known, and is never passed on.

Episode pictures are TMDB's whole scene at 300 by 169. Many servers name its 600
by 900 size, a tall strip cut from the middle. Some keep copies under TMDB's
file name, or under the MD5 of it. Where any list names the original, the
original is published. Other addresses on a server's own machine are never
passed on.

## Seasons in another entry (`scripts/split_seasons.py`)

Only entries of the same server, with the same `languages`, in folders that name
the same language. One goes on in the other when:

1. a season that both have is the same one by its dates or names; or two seasons
   have exactly the same episodes; or they have none in common, and one starts,
   by number and date, near where the other stops;
2. no season that both have speaks against it, and later seasons start later;
3. at least half of the added season's episodes have a date or a name, each a
   different one, and the entry does not have them yet.

That leaves out countries with the same show name and ID ("Big Brother"),
languages numbered as seasons, and one season that another entry splits in two.
Specials (season 0) are never added.
