# What the guide knows of a show and a service does not

A server lists a show once per language and upload, and knows nothing about the
other entries. So an app sees different pictures for one episode, or none, and
season 6 of a show is missing although it stands in another entry. Most uploads
name an episode only by its number. The guide reads all lists, asks TMDB, and
settles all three.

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
    "seasons": {"server_1:series:9022": {"2": "server_1:series:6209"}},
    "names": {"2": {"1": "Ouroboros", "2": "Breaking Brad"}}, "last": {"2": 6}, "running": 2,
    "numbered": {"server_1:series:427": {"2": false}}}}}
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

**Name** of episode `e` of season `s` for the entry `c` that has the episode. A
name that the service itself gives comes first. Otherwise it is `names[s][e]`,
in English, but only if the entry counts the season as TMDB does:

1. `numbered[c][s]` says so, if it is there: `true` or `false`.
2. Otherwise the entry's last episode of season `s` has the number `last[s]`. In
   the season `running`, which still gets episodes, it can be lower.

In every other case the episode keeps its number, and so does an episode whose
title in the service states another one: `Kanaa_E257_03.08.23`, listed as
episode 1. `episode_names.named_alike` and `states_another_number` are these
rules in code.

## What happens in the episodes (`skytvplayer/show-stories/`)

On 26 December 2026 the services told a story for 34 in 100 episodes on server 1,
29 on server 2 and 4 on server 3. TMDB tells them for most shows, in the same
answer that has the names. They are ten times as long as all the rest, so they
have files of their own, 512 of them: a show is in `stories_NNN.json.gz`,
NNN = `tmdbId` % 512 in three digits. An app asks for both files at once.

```json
{"schemaVersion": 1, "file": 478, "shows": {
  "84958": {
    "stories": {"2": {"1": "Loki finds himself in a battle for the soul of the TVA."}},
    "last": {"2": 6}, "running": 2, "numbered": {"server_1:series:427": {"2": false}}}}}
```

`last`, `running` and `numbered` are those of the names, and an entry takes the
stories of a season by the same rule: only if it counts the season as TMDB does,
and never for an episode whose title states another number.

- **The service's own story comes first**, in its own language. What it says of
  the show is no story of an episode: the show's own text, or one that three
  episodes share. Server 2 had the same line on all 377 episodes of "Shark
  Tank", and on 17,000 of its 124,000 episodes with a text.
- "Plot unknown", "No overview found" and the like count as nothing. A story
  ends after 600 letters, at a sentence or a word.
- A season is listed only where an upload lacks a story, or where the guide does
  not know the upload's episodes yet. Shows for adults get none.
- The best known shows come first when all together are longer than
  `MAX_STORY_TEXT`, so the site keeps its room.

An answer from before the stories were kept is asked for again, the best known
shows first (`ListedShow.told`). Until then its names stay.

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
the same language. One goes on in the other when TMDB's list of seasons proves it
(`episode_names.listed_seasons`): each entry has a season that is TMDB's, by its
dates, names or last number, none that is another one, and none that goes on far
beyond it. The added season must be on that list. Otherwise:

1. a season that both have is the same one by its dates or names; or two seasons
   have exactly the same episodes; or they have none in common, and one starts,
   by number and date, near where the other stops;
2. no season that both have speaks against it, and later seasons start later;
3. at least half of the added season's episodes have a date or a name, each a
   different one, and the entry does not have them yet.

That leaves out countries with the same show name and ID ("Big Brother"),
languages numbered as seasons, and one season that another entry splits in two.
Specials (season 0) are never added.

## Names of episodes (`scripts/episode_names.py`)

"Breaking Bad - S02E05" is all that many uploads say. TMDB has the names, but a
wrong name is worse than a number, so an upload takes them only where its air
dates or its own names agree with TMDB's (rule 1 of the pictures above), or
where nothing can be compared and its season ends with the same number. "Episode
5" is no name and is left out. So is a name that most of a season share but for
a number (the show's own name, "Week 3"), and so are seasons whose names nobody
needs.

`episode-names.yml` asks TMDB after each title refresh, new and well-known shows
first, for 30 minutes at most. A running show is asked for again after a week,
the others after half a year. The answers stay in the Actions cache
`episode-names-v1`, where the next title refresh finds them.
