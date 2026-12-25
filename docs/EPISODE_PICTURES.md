# One set of pictures for every language of a title

A server lists a title once per language and upload. Apps keep a picture by its
address, so a second address for the same picture is a second download, and a
language that came without episode pictures shows none although another has them.
Entries with the same `tmdbId` therefore have the same artwork:

- **Poster and background** of a movie or show: the one that most entries of the
  title have on that server, TMDB's before a server's own.
- **Pictures of episodes:** the one that most entries of the show have, on any
  server. `scripts/shared_pictures.py` settles them, for the title lists
  (`stillUrl`) and for the files below.

## When two entries share the pictures of a season

A wrong picture is worse than none, so they must number the season alike:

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

## Addresses

Episode pictures are `https://image.tmdb.org/t/p/w300/<file>`, the whole scene
at 300 by 169. Many servers name TMDB's 600 by 900 size, which is a tall strip
cut from the middle. Some servers keep copies under TMDB's file name, or under
the MD5 of it. Where any list names the original, the original is published.
Other addresses on a server's own machine are never passed on.

## Small files for the apps (`skytvplayer/episode-pictures/`)

Asking the service for a show's episodes is much quicker than reading a title
list, but the service only knows its own pictures. So `scripts/episode_pictures.py`
writes the settled ones into 256 files of about 14 KB. No index is needed: a
show is in `shows_NNN.json.gz`, NNN = `tmdbId` % 256 in three digits.

```json
{"schemaVersion": 1, "file": 222, "shows": {
  "84958": {
    "pictures": {"2": {"1": "d4S2xNIEb0DNUxi3L6p1SDxNiLR.jpg"}},
    "otherwise": {"server_1:series:427": {"2": {"1": ""}}}}}}
```

An app shows the episodes at once and does this for season `s` and episode `e`
of the entry with the content ID `c`:

1. `otherwise[c][s][e]`, if it is there. Empty means the service's own picture.
   Only entries that number a season in another way are listed.
2. Otherwise `pictures[s][e]`.
3. Otherwise the service's own picture.

The feed is optional. The files carry no time and change only with a picture.
`index.json` names their checksums, for `check_publication.sh`.
