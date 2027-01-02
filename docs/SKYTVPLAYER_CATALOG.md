# SKYtvPlayer movie and TV database

The GitHub publisher builds a separate movie and TV database for SKYtvPlayer
from Server 1, Server 2, and Server 3. The app downloads published JSON instead
of scanning the provider's complete VOD library to build its browsing screens.
Provider credentials remain in GitHub secrets and the app's signed-in session.
Playback still uses that session.

The VOD database is published independently of the live EPG refresh. This
repository supplies its Android integration contract. The additive series
metadata version 2 contract below is intended for the next app beta; publishing
it does not itself update the Android reader. Confirm rollout from the hosted
index and series manifests before relying on the new fields.

## Published location

The app's stable entry point is:

[SKYtvPlayer index](https://sky2135.github.io/skytv-epg/skytvplayer/index.json)

The output directory is `public/skytvplayer/`, deployed with the existing
`public/EPG/` JSON guide. The app fetches the index over HTTPS; copying generated
data into the Android source folder is unnecessary.

The index has `schemaVersion: 1`, `appName`, `generatedAt`, `serverCount`, and a
`servers` array. Match the authenticated app server using its exact ID:
`server_1`, `server_2`, or `server_3`. Provider identifiers are scoped to that
server; a title on another server is not a playable substitute.

The version 2 series contract adds `seriesMetadataVersion: 2` to the index and
each series manifest. The primary `schemaVersion` remains `1`; this does not
change movie, episode-file, EPG or playback identities. Normal full series
records have 45 top-level fields: the existing 37 plus eight additive fields
documented below. A reviewed correction can also carry `metadataEvidence`.
Version 2 records include all eight additions together, including explicit
`null`, `false` and empty-list values. Legacy records without the entire added
set remain readable; do not interpret missing fields as confirmed facts.

Each server contains these references:

| Field | Purpose |
| --- | --- |
| `movies` | Separate movie manifest, provider categories, and movie shard references |
| `series` | Separate TV series manifest, provider categories, and series shard references |
| `home` | Small compressed discovery database with ordered shelves and preview records |
| `epg` | References to existing programme and live metadata JSON when available |

All VOD `file` values are relative to the index directory, including references
inside the dataset manifests. A VOD artifact reference contains `file`,
`sha256`, `compressedBytes`, `uncompressedBytes`, and `recordCount`. The SHA-256 covers the exact hosted
bytes before gzip decompression. For a plain JSON manifest, compressed and
uncompressed byte counts are equal. A manifest's `recordCount` counts its
shards; a shard's count counts its `items`. EPG references contain only `file`,
`sha256`, and `compressedBytes`; the existing EPG manifests retain their own
guide and metadata validation contracts.

Movie and series manifests have `schemaVersion`, `serverId`, `dataset`,
`generatedAt`, `totalRecords`, normalized `categories` with `id` and `name`, and
`shards`. The datasets are `vod-movies` and `vod-series`. A shard carries the
same server and dataset identity and an `items` array. Each shard has one media
type, at most 500 items, and at most 512 KiB compressed.

Each movie/series shard reference also lists its `languages` as a browse hint.
Together with `providerCategoryIds`, these hints let the app download only
shards that may contain a selected language or provider category. Check each
record against the selected language after loading it.
Records are ordered by provider category and then provider ID. Each shard
reference includes `providerCategoryIds`, so a category view can download only
the shards that may contain that category and then filter their records.

Use the generated contract, including the `file` reference key. The Android
project's older example documents used `path` and example server IDs with
hyphens; those examples are not an implemented VOD reader.

## Title and playback identity

Every public record has a stable catalog key in `contentId`:

```text
server_1:movie:123
server_1:series:456
```

These keys join discovery shelves to title records. They are not Xtream stream
IDs. Movies also carry `providerStreamId` and a sanitized container extension;
series carry `providerSeriesId`. Preserve these values as strings when adapting
to the Android models.

| Android model | Published value |
| --- | --- |
| `VodMovie.streamId` | `providerStreamId` |
| `VodMovie.categoryId` | `category.id` |
| `VodMovie.containerExtension` | `containerExtension` |
| `VodMovie.directSource` | `null`; resolve privately at playback time |
| `VodSeries.seriesId` | `providerSeriesId` |
| `VodEpisode.id` | Provider episode stream ID from a verified episode record |

The public database contains no provider API origin, username, password,
playback URL, direct source, or signed access token. The app resolves the title
through its authenticated server when Play is selected. Do not construct a
playback URL with the prefixed `contentId`.

## Metadata and episode coverage

Provider facts remain available when external enrichment has no confident
match. A title in no category that nobody could identify has an unknown adult
status, `null`: some providers mark everything as not adult.
Unknown language stays `und`.
Original language and provider edition classification remain separate facts.
A market tag or market name in a category, or a title code a provider uses on
most titles, is language evidence (see "Provider language conventions" below).

An unknown adult status hides a title from everybody who hides adult titles. It
becomes `false` where the title's category vouches for it
(`scripts/vod_harmless_folders.py`), which it does when

- at least 20 of its titles were looked up, and at most one in 200 of those is
  for adults,
- at least 5 were looked up, none of them is for adults, and no title in the
  category has a name that raises a doubt,
- it has the name of a TV channel that is not for adults, such as `GEO TV`,
  `ENGLISH | (Sky Crime)` or `SUN TAMIL`: services record shows from the channels
  that they carry, or
- its name says sport, religion, children, lessons, music or awards, such as
  `FIFA WORLD CUP | QATAR REPLAY` or `رمضان أطفال 2026`.

The last two don't count when more than one title in 20 is for adults or has a
doubtful name. The channels come from the live lists of the published guide
(`--live-lists`), where they need a guide, a place in the public register of
channels or a second server that carries them. Without the files that rule is
left out. A title whose own name raises a doubt stays `null` everywhere, and so
does everything in no category, or in one that nothing vouches for.

On 25 December 2026 the first rule settled 11,286 of 13,463 unknown titles on
three servers. On 26 December the others settled 1,058 of the 2,519 that were
left, 905 of them on one server, where 54 shows of Sun Tamil, the 56 matches of
the World Cup and the 30 parts of the Quran had been hidden. Episodes among the
movies take the mark of their show, which gave 254 more. A fresh agent read the
titles, mixed with others that stay hidden, and found none for adults among
those that appear. Most of the rest are 932 dance clips in no category.

A provider's own marks around the year are taken off before the lookup:
`Leo (2023)'`, `Turbo (2024) ( TELUGU)`, `Ayngaran 2022),`,
`Baghead [HEVC] (2024)`. Words that name a part of an event, such as
`(Main Card)` or `Part 2`, stay (`_marks_around_year` in
`scripts/vod_title_cleanup.py`).

Supplied TMDB IDs are hints. Title and year must independently corroborate both
new responses and cache entries before external metadata is published. Cache
keys include the matching policy and display identity. Compatible old cache
entries are migrated only when their original title and year corroborate the
displayed work; an unrelated stale match is never a fallback.

Reviewed record-specific corrections are guarded by server, media kind,
provider ID and exact display identity in `data/vod_reviewed_corrections.json`.
They preserve provider audio fields and carry public source URLs in
`metadataEvidence`. `metadataMatch: reviewed_correction` distinguishes these
facts when a verified external match is unavailable. Rejected identities lose
their inherited synopsis, artwork and dates. Unverified provider TMDB IDs are
withheld from the app catalog so they cannot join unrelated trending records.
The release validator rejects known wrong IDs and lost reviewed facts.

`language` and `languages` classify the provider version. TMDB's
`originalLanguage` describes the work's original language, in the standard code:
TMDB's own `cn` for Cantonese is published as `zh`. Series use the
reviewed provider naming convention in this order:

1. Explicit `audio_languages` or `audio_language` evidence takes precedence.
2. An anchored edition suffix such as `(Hindi)` or `(Hindi/Tamil)` identifies
   the named version, ahead of generic provider language and category labels.
   Bounded year, quality and codec wrappers do not hide that suffix, nor do
   other bracketed notes behind it: `(Hindi) (Kids)`, `(Tamil) (CAM)`. One typing
   slip in a bracketed name is read (`(Tukish)`, `(Malyalam)`). A language word
   inside a title, such as *Hindi Medium*, is not an edition suffix. `(UK)` is
   the country, as in *The Office (UK)*, not Ukrainian, and `(ENG-SUB)` says
   nothing about audio.
3. A multilingual marker retains the verified original and any explicitly
   named languages, with unknown additional languages left unspecified.
4. A bare title means the original version under this provider convention,
   using `originalLanguage` only after the work's external identity is verified.
5. A bare title that nobody could identify is English when the lists prove that
   the show was made in English (`scripts/series_original_language.py`). One of
   these is enough, and nothing may point to another language:
   - its label names the United States, United Kingdom, Australia or New
     Zealand: *The Office (U.S.)*, *The Traitors US*;
   - its folder holds shows made in English: at least 75% of the folder's bare
     titles are identified and at least 90% of those are English originals, as
     in `ENGLISH | BBC` (not `ENGLISH | NETFLIX`, where 42% are not);
   - every identified show of that name and year, on any server, is English.

   `originalLanguage` stays `null`, because the work is still unidentified.
6. Otherwise publish `und` and `["und"]`. Most of these are Indian, Pakistani,
   African or Balkan shows, so unknown never means English by itself.

An `ENGLISH | AMAZON PRIME` folder cannot override a Hindi edition or a verified
Hindi original under this convention. The original display title and category
remain unchanged. Naming-based classification is not a probe of playable audio
tracks; the app must not invent additional language options from it.

A provider names one sound track of a file at most, so "Harry Potter (2026) [MULTI]"
was published as English like "Harry Potter (2026) [ENG]" beside it, and apps, which
offer one choice per set of languages, showed one and hid the other. The English of
that copy has a narrator, so viewers need both. `data/vod_file_languages.json` holds
the languages of single files whose sound tracks were read. They count like the
provider's own `audio_languages`, for the same number under the same title only
(`scripts/vod_file_languages.py`). For the other copies of this kind, apps go by the
label: `docs/VOD_VERSIONS.md`.

In December 2026 that list got nearly all movies that server 2 calls "Multi Audio".
Until then such a copy had the language its film was made in: *Night of the Killer
Bears* was Thai, although the file has no Thai, but English, Hindi, Tamil and Telugu,
and nobody who picked one of those four could find it. The language a film was made
in stands first when the file has it, because apps name two languages beside a title.
`scripts/read_file_languages.py` opens the head of a file, one file at a time and none
while somebody watches with the same account. A file gets no row when one of its
tracks doesn't tell its language, or when several tracks all say English, which many
programs write on everything.

A show that steps 4 to 6 settle can speak more than its name says. *Squid Game*
in `ENGLISH | NETFLIX` is the English dub, and as a Korean show nobody who picked
English could find it. With each episode a provider sends the language of a sound
track, read from the file. Such a show takes those languages as well
(`scripts/vod_series_sound.py`): `["ko", "en"]`. They are added and never replace
one, because a file with five tracks is sent with one of them. Many programs
write English on every file, and one network writes Tamil on its Telugu shows,
so the folder decides what to believe:

- English counts where it leads: at least ten identified shows, and at least 40%
  of them made in English. It has to stand on a third of the episodes that name
  a language and a quarter of all.
- Another language counts there as well, and in every folder with two more shows
  of that language. It has to stand on a quarter of the episodes that name one
  and a tenth of all.
- Nothing counts in a folder whose tag stands for a language the lists cannot
  show, such as `[IS]` and `[MK]`.

Whoever adds a Pakistani or Indian drama to TMDB often leaves its language at
English. In a folder of one language, such as `HUM TV`, a show that is English
only by a match with fewer than ten votes takes the folder's language instead,
unless another network than the folder's own made it. Those matches don't count
either when the folder's language is learned. Any other match with so few votes
is often a namesake, and the show counts in the folder's language as well.

Movies follow the same order, with one more step before 4: the words of their
category. `Rose (2026) [GER]` in `VOD | English 2026` is German, because the
title says so. Without such a label the category decides. `ENGLISH | HINDI
DUBBED` holds English films that speak Hindi, so only Hindi counts. A foreign
film in `ENGLISH 1999-2020` counts as its own language and English, because the
copy may be dubbed or subtitled; a Telugu film in `TAMIL | 2023` is Tamil only,
as those are dubbed. A film with fewer than ten votes and exactly the provider's
name doesn't add a language: too often it is a namesake.

### Categories that stand for a network

A provider looks its shows up by name alone, so a well-known show can carry the
date and picture of a foreign namesake, and the date then confirms the wrong
show: *Chernobyl* in `ENGLISH | HBO MAX` became a Russian series. Which networks
a category stands for is learned from the shows identified in it
(`scripts/folder_networks.py`), never from its name: networks that made at least
a tenth of them, together at least half, with ten or more identified.

A show there that is from none of these networks takes the one show of the same
name that is, when any list has already identified it. An unidentified show
takes it when its year is missing or at most one off. An identified one gives up
its identity only to a show with ten times the votes (and at least 20), or to
one in the language of 85% of the category when its own is another. A title that
writes a year or the present show's language decides for itself.

### Copies of an identified title

Every copy of a movie or show is looked up on its own, so one can wait or fail
beside twenty that have their picture and description. When all identified
titles of the same name and year, on all servers, are one work, the copy takes
that work's details (`scripts/vod_copies.py`), and nothing is looked up.

A name can be two works, so more must agree. The picture the provider gives the
copy may not be another work's. Works in that language must be at home in the
copy's category: at least three, and 5% of what is identified in it. A short
name (one word, or under 9 letters) also needs a work with 50 votes; a name of
15 letters or more needs no category. The work's own picture settles it alone.
The copy's own lookup, when it comes, takes precedence.

Lists also write a name in their own way. A title without a copy of its very name
and year is compared once more by the words of its name, without accents, signs
and spaces and without what only tells its kind: `Dont Breathe 2`, `VHS94`,
`مسلسل الذئب الوحيد مدبلج` (a Turkish show, dubbed into Arabic). A work of that
year counts as above. When the year is one off, or missing, the work must be the
only one of that name in all lists, and it takes more proof:

| The title | What it needs besides |
|---|---|
| has a year that is one off | 15 letters, or 50 votes and a language that is at home in the category |
| has no year | a language that is at home, 9 letters, and 50 votes or 15 letters |
| either, in a category that speaks one language | 9 letters in two words |

A category speaks one language when 60% of what is identified in it is in that
language, and it isn't English. Arabic and Hebrew letters count one and a half
times, because these scripts write few vowels. A work for adults is never given
in this freer way.

### Indian films under another spelling

Indian names have no fixed spelling in Latin letters, so a lookup by name misses
many: "Nai Naveli" is *Nayyi Navelli* in TMDB. Short English names find a foreign
film instead: *Luca* in a Malayalam category is not Pixar's. For the movies of all
servers `scripts/vod_indian_films.py` asks TMDB for the lists of all Hindi, Tamil,
Telugu and other Indian films since 1931, year by year, and compares the names
itself: as written, by sound, by consonants, or up to the subtitle. When none of these
agrees, a film of the title's year, or of the year before or after, counts whose sound
is nine tenths the same: "Sankrathiki Vasthunam" is *Sankranthiki Vasthunam*. The name
needs nine letters for that, and its numbers must be the same.

A category is Indian when at least half of what is identified in it is, and only
films in the languages at home there (as above) are compared. Titles with one code
in front are a category of their own: `VOD - INDIA` also holds a thousand `ENG - `.

- A title without details takes the film of its year. A film of the year before or
  after needs a longer name, and so does a title without a year, whose film must
  also be from the years which the category holds. Two films that fit give nothing,
  unless one has 20 votes and ten times those of the other. Without the film's own
  year a film that well known counts against the find in every Indian language. When
  the provider's own ID is a film whose name agrees, that film counts, in any category.
- A title with the details of a film that is foreign to the category takes the film
  with the same name and year. One of another year takes its place only when the
  foreign film has under 50 votes, or when a quarter of the known foreign films in
  the category have an Indian namesake, and never when the film was made in India,
  Pakistan, Bangladesh, Sri Lanka or Nepal.
- A film that is dubbed into Hindi mostly gets another name there. A category holds such
  dubs when ten of its titles without details, and one in ten, end with the name of a
  film: "Chennai Central (Vada Chennai) 2020", "Har Din Diwali Prati Roju Pandage (2020)".
  The year is that of the dub, so the film can be up to 20 years older there, up to 10
  when its name is the whole title ("Kanithan (2020)" is of 2016), and up to 3 when a
  single word stands before it. A name without brackets that ends other names as well
  ("Army Khiladi") tells nothing, and neither does one that two films of these years have.
- A film that came out more than 30 days after the server got the title is another one,
  and so is one of under 40 minutes without 10 votes: servers seldom have short films.

The lists are kept for about a month, those of the last two years for four days, and
nothing is compared before all are there. `--indian-film-requests` is the most that
one build may ask; without it nothing is searched. The log says how many titles took
the details of a film and how many still wait for them.

### Episodes among the movies

Some providers sell the episodes of a show one by one, as movies: "Indian Idol
12.S12E01". No lookup can find them. When the show with exactly the name in front of
"S12E01", "Season 2 - Episode 161" or "- Ep167" is identified in the list of any
server, they take its description and its pictures, unless the provider has its own, and
its adult mark (`scripts/vod_loose_episodes.py`). They stay movies without a TMDB ID,
because the number of a show is another work's among the movies, and they don't take its
date.

The weekly evenings of a show are called by their day: "WWE.NXT.2020.08.05", "WWE Main
Event 7th August 2025". They take the same from the show with exactly the name in front of
the day when the lists have three or more such titles of that name. A single one can be
an event of its own.

### Films told by the length of their file

A lookup by name and year often finds an unknown short film: `Oculus (2013)` is a
Dutch short of 14 minutes, and also the horror film of 104 minutes that TMDB dates
2014. The provider knows how long its file runs, and
`scripts/vod_file_lengths.py` compares that with TMDB. It asks the providers about
the movies that show a film of up to 40 minutes first, then about movies without
details, the newest first, for 600 seconds per server and build. What a file said
is kept in the private build cache (`file-lengths/`) as long as its title stays the
same, and a file that said nothing is asked again after seven days, behind the movies
that were never asked for: a provider can leave the length out for a while. Only a
length that the provider measured counts, which its answer shows by a bit rate or a
picture size. The clock (`01:23:08`) goes before the number of seconds, in whose place
one provider writes minutes.

- A file of an hour or more, at least twice as long as the film shown, holds another
  film. A movie without details can be any film.
- The film must run as long as the file, within three minutes or 5%. The
  provider's own ID counts first when the year agrees as well. Otherwise it is the
  film with exactly the name of the title, or with a subtitle behind it, from the
  same year or the one before or after; one that agrees to the minute goes before
  one that does not. A film of the year before or after with under ten votes must
  agree to the minute or be in a language that is at home in the category (as
  above). Of two that fit, only one with 20 votes and ten times those of the other
  counts, and a film of that year without a running time leaves the choice open
  when as many people know it.
- A film of another year must agree to the minute, be in a language that is at
  home in the category and have been out when the server got the title. For a
  title without a year the language is enough, or that no other film has the name.
  With more than eight films of that name nothing is chosen.
- Two films rarely share a name of 16 letters or more, so its year and language don't
  matter: *The Painter and the Thief (2013)* runs for 107 minutes and is the
  documentary of 2020.
- When nothing fits, the movie loses the details of the short film. A short with ten
  votes and a name of its own stays: *Cat Burglar* is interactive, and its file holds
  every ending. So does one with a long name that no other film has: TMDB says that
  *UFC 288: Sterling vs. Cejudo* runs for 3 minutes.
- Copies of the same name, year and wrong film follow, also those whose file nobody
  could read. A film with under 50 votes must be at home in their category.
- Later steps can bring a short film back: through the picture that the provider sent, or
  a copy whose first lookup had no answer that day. So the picture goes too when it is one
  of that film's, and at the end all movies are compared once more.

`--file-film-requests` is the most that one build may ask TMDB for these films;
without it no file is read.

The same answer can hold a description that the provider wrote itself, and many Arabic
films, Polish documentaries and stage plays have no other one. A movie that nobody
identified shows it when the answer has no TMDB ID: beside an ID stands TMDB's text about
that film, which was another one for a third of 60 movies looked at. The text needs seven
words that the title has not. Left out are one that begins with a small letter, one that
more than three titles have, and one with an address or a word of the login in it. Of 81
texts looked at 69 were about their movie, eight were not, and four could not be told;
those faults are the provider's own. What a file said stays when a later answer leaves
it out.

### Films whose file holds a namesake

A provider looks its movies up by name, and of two films with one name it takes the wrong
one now and then. It writes the year of that one behind the title and its ID beside it, so
our own lookup can only agree. "Parasite (2004)" showed a horror film of 93 minutes, while
its file runs for 132, like the Korean film of 2019. It also takes a better known film whose
name only holds the one that it looks for, and calls the title after it: "Avengers: Doomsday
(2024)" was *Doomsday* of 2008, and "Doctor Strange (2016)" the Tamil film *Doctor*. An app
shows all titles with the ID of a film on one card, so such a file stood there as a copy of
the other film. After the steps above `scripts/vod_wrong_films.py` compares the length of the
file with the film that a movie shows. A length that doesn't fit is mostly another cut of the
film, so it proves nothing alone. One of these must speak for the other film:

- **The same file.** Servers have many files in common. Of 11,286 pairs of titles with one
  name whose files were equally long to a tenth of a minute, 94% showed the same film. When
  another title has the name and the file and shows a film of that length, both hold that
  film: "The Hunt (2020)" is the Danish one of 2012. A movie without details takes it as
  well. A film from elsewhere in an Indian folder counts here only when it is as long as
  the file to the minute.
- **The same file under a part of the name.** The name of the other title stands within
  this one ("Doomsday"), or goes on where this one ends ("The Killer" and "The Killer -
  Mission: Save the Girl"). Many names stand within others, so the two files must be equal
  to the tenth of a minute. They may be a tenth apart when the film that is shown came out
  after the server got the file. Of 2,758 movies whose file was far too short or too long 88
  had such a partner, and of 28,551 whose file fits 47. By chance it is mostly a film that
  nobody knows. So the film must have ten votes, be of about the title's year, have been new
  when the server got the file, or be in a language of the folder. TMDB is also a little wrong
  about many films: "Dream House (2011)" runs for 92 minutes and not for 84, like *House* of
  1985. Of 6,200 movies whose file is off by less than 12% eight had such a partner from
  another time, and by chance it would be nine. So there the other film must be from within two
  years of the title or have come out in the year before the server got the file, and the title
  must have no word that the other name lacks, apart from an article: "The Villain (1979)" is
  *Villain* of 2020, and "Sissi - Jonge Keizerin (1956)" is not *Sissi* of 1955. A file up to a
  fifth shorter than its film can be a cut of it, or a copy with 25 pictures a second: "Fist of
  the North Star (1995)" runs for 88 minutes and not for 103, like *The North Star* of 2016. So
  there the other film must be from within a year of the title or new, unless another file of
  the film that is shown is as long as TMDB says. An Indian one that takes the place of a
  stranger in an Indian folder needs none of that. When TMDB doesn't know how long the film runs
  that is shown, only one from elsewhere in an Indian folder gives way. The title takes the name
  and the year of the other film too, behind its own code, and loses the picture that the
  provider sent. The last publish knows it only under that name, so when its lookup waits, the
  title comes without details. Then the film that the server names for the file stands for the
  one that it would show.
- **The film that the server names.** Here the server is right and our lookup, which goes by
  the year, is not: "The Witch (2015)" is the known film, which TMDB dates 2016, and not a
  Russian one from 2015. The server's film takes the place of one with ten votes at most when
  it has 100, the name of the title in any language, about its year and the length of the file
  to the minute.
  In a folder with more films in the language of the one shown that one stays. It also takes the
  place of any film that doesn't go with the file, when it has the name, is from within two
  years of the title and agrees to the minute: the file of "Alive (2020)" runs for 91 minutes
  like the film of 2018 that the server names, and "#Alive" for 98. One with fewer than ten
  votes must be from the title's very year or in the language of its Indian folder. An Indian
  film in its own folder is often cut, so there it stays beside one from elsewhere. This is the
  only way in which a film for adults gives way.
- **An Indian folder.** A film from elsewhere is in doubt there from the start. An Indian
  film of the name takes its place when it fits the file and is from the title's year, was
  new when the server got the title, or agrees to the minute. The only one of the name in
  the folder's languages may be 10% longer than the file: "TM - Black" is the Tamil film of
  2024 and not the French one.
- **The very same name, and the length to the minute.** By chance that is so for one title
  in thirty, mostly with a film that nobody knows. So the film must be of about the title's
  year, or have as many votes as the one shown (100 are always enough, 10 the least). With
  fewer than ten votes it must be from the very year, or in another language than the one
  shown that is at home in the folder, when the file can be a cut like that: "With This Ring
  (2015)" runs for 87 minutes and not for 105, like an unknown film of 2016. A longer file is
  no cut: "Prodigy - 2017" runs for 111 minutes and not for 80, like the unknown one of 2018.
  A better known film that fits nearly as well leaves the choice open, and so does one of the
  title's year in another cut.

A film that came out later than 30 days after the server got the title is never the one, and
neither is one from more than a year before when the file was recorded in a cinema: "Hexed
(2026) [CAM]" is not the *Hexed* of 1993, although it is as long. Apart from the film that the
server names, one that is about as long as the file stays. So does *Choose Love*, in which the
viewer chooses what happens: TMDB counts 130 minutes, and one viewing takes about 77. A title
that shows a film which by its day can't be the one loses its details at the end, when 50
people voted for that film and the file is 12% shorter or longer: "Jungle Cruise (2021)" ran
for 90 minutes, eight months before the film came out. TMDB has a late day for some films that
hardly anybody knows, so they stay.

The films are compared twice: early, so that no copy takes a wrong film, and again after the
last step, because many titles get their details from a copy or by a name in between.

All movies get measured for this, behind those of the step before. First come the titles that
show a film from after their own day, with every title whose name stands within theirs, since
one of these can have the same file. Next are movies whose name several films in the lists
share, and those that show a film from elsewhere in an Indian folder. The others follow, the
newest first.

### Shows told by their episodes

A provider looks its shows up by name alone, and the first day that it sends with
them comes from the same lookup, so a wrong show confirms itself. *Suits* on server 1
had the details of the Japanese remake with 26 episodes, while the server held all
nine seasons of the American show. `scripts/vod_show_episodes.py` compares how many
episodes of each season a server holds, specials left out, with the seasons of every
show of that name on TMDB. First come the shows that hold more episodes than theirs
has, or whose days or files (see below) speak against it, then those without details,
then those in the folder of a network (as above) that is not theirs, or with a later
season than theirs has.

- The seasons must have nine of ten episodes in common, or six of ten when the first
  day is that of the show, too. One season of under 12 episodes only counts with the
  first day or the folder's network behind it. For a title without details a well-known
  show (20 votes) or a name of 16 letters is enough, the year, or the language that the
  whole folder has.
- An unknown show needs more than its name: a language that is at home in the folder
  or that the title names, and a first day within two years of the provider's. Seasons
  of three different lengths settle it alone.
- A title gives up the details that it has when their show has no room for the episodes
  on the server, or when the other show has clearly more in common with them and the
  first day or the folder's network speaks for it. A folder of the network that made
  the present show decides for that one.
- How long the files run can only speak against a show: they are as long as the
  episodes of the show that the title has, or all 30% shorter or longer. Where TMDB has
  hardly two lengths for a season, that is the time a channel gives the show, with its
  advertising, and files that are a little shorter say nothing.
- Of two shows that fit, the one with the network and the first day counts, then one
  with 20 votes and ten times those of the other. Otherwise nothing changes.
- A title without details also takes the one show of its name that began on its first
  day, or one with another name that began that day and has the same seasons.

A provider looks up the episodes, too, and says on which day each was first shown. Those
days are often right where the title has a namesake: *The Good Fight* on server 1 was a
Chinese series, with the days of the American one. So where the numbers settle nothing:

- The days count for a title without details, and for one whose show was not on the air:
  eight of ten days lie over 30 days before its beginning or after its end. The right
  show had six of ten episodes on their days, in the season with the most of them.
- That lookup goes wrong as well, so nothing else may speak against the show. Its language
  is at home in the folder and not another one than the title names, the year in the title
  falls into its time, it has room for the episodes, it began no later than 30 days after
  the server got the first file, and no namesake has far more in common with the seasons.
- A show from the network of the folder stays, and so does one with more of the episodes,
  unless its own files speak against it: they are too many, they run otherwise, or they
  came before it began.
- "Paramedics AU" is the *Paramedics* that ran on its days.

A running show gets its files one by one, a day or two after each episode was shown, and no
lookup of a provider stands between those days and the show. *The Howard Stern Show* on
server 1 was the one that ended in 2005, while its files came every week in the autumn of
2026, two days after each new episode. So these days count where the ones above say nothing:

- They are read from the season whose files came on the most days: at least three, a week
  or more from the first to the last, and nine of ten files in the order of their numbers.
- A title is looked at when its show began over 30 days after the first of these files or
  ended as long before it, or when it lacks the season. The show stays when it ran just
  before the files came, and when more than a third of all episodes are from its other
  seasons ("Dark Matter" holds the first season of one show and the second of another). In
  the folder of its network it stays when it has any of them, unless the other is from there.
- Eight of ten episodes of the right show ran in the 30 days before their files came.
  Its season can have another number on TMDB, as the 24th of *American Idol* is the ninth
  of a show there, or its name goes on after a colon, as in "Crime Patrol 2026: Crime Ka
  Current Season". Then the files must have come after the same number of days each time,
  a week at most.
- The language, the year, the first file and the length of the files can speak against it
  as above. A language also counts when the title names it, "Bigg Boss Marathi".

A name is asked for in its other spelling, too, when TMDB finds no show of it, or only the
present one while the episodes speak against that: "&" for "and", and "Snow Fall" is
*Snowfall*, not the Chinese show. Then its article can miss, too, or what stood behind its
comma: "Piano" is *The Piano*, and "Sister" is *Sister, Sister*.

The numbers alone also settle it for a title whose show lacks more than a third of the
episodes on the server. The one namesake with most of them (six of ten, five when people
know the show) takes its place when the present show speaks another language, which is not
at home in the folder either: *Location, Location, Location* was Danish. Otherwise the
present show must have hardly any of them (one in ten), and not have been running when the
server got its files. A new season can have another number on TMDB: *Big Brother* of 2023
is the 20th series, and the first of a show there.

A provider's wrong lookup can change the title, too. *The Boys* stood in server 2's list as
"The Hunt", and *The Sopranos* in server 1's as "Talking Sopranos". The files keep the name
that they came with, "The Boys - S01E01", so that name counts when more than half of a
show's files have it, the first one among them, or nine of ten. Where it is not the title:

- The show is looked up under the name on its files, by the rules above. The title counts
  only while TMDB finds the show that it has under that name, too (*Money Heist*, "La casa
  de papel"). If not, its details and its year go. They also go when that show began over
  30 days after the server got the first file: those of "Planet Earth III" on server 1 are
  *Planet Earth II*, and came a year before the third series.
- The only show of the name is the right one when it has room for the episodes and its
  name has at least four letters. TMDB has many Indian soaps with hardly any episodes.
- Server 2 cuts names at their last comma. So "Inc." can be *Alex, Inc.*, when the episodes
  prove it.
- The title is then the one on the files, with the name spelled as TMDB does. When nobody
  knows the show, it is shown under that name without details, unless the two names are
  spellings of one ("Illegals", *Illegal*).
- A title with a code in front, "PL - Wiedźmin", can be a translation, and "Big Brother UK"
  says more than its files, "Big Brother". Such titles stay, and only take the details.

After all other steps, a show loses its details when it began more than a year after the
server got the first file, because those are another show's, even when nobody knows which:
"Love Next Door" on server 1 has three episodes of 2022, and showed the Korean series of
2024. TMDB has a wrong first day for some shows that hardly anybody knows. So one with
fewer than 20 votes and nine of ten episodes in common stays, and so does one of which TMDB
has five episodes or fewer.

`--show-episode-requests` is the most that one build may ask TMDB for these shows, about
three for each name; without it nothing is compared. Answers are kept, and the log says
how many shows still wait.

### Indian and Pakistani shows under another spelling

Shows from India and Pakistan have no fixed spelling in Latin letters either, and many
servers write more behind the name: "Pandian Stores", "Qurbaan Hua ZEE5", "Bigg Boss 17".
TMDB has fewer than 6,000 of them, so `scripts/vod_indian_shows.py` asks for the lists of
all languages of India and Pakistan and of all shows made there, and compares the names
itself, as for the films. It only looks at shows without details in categories that name
one of these languages ("SUN TAMIL"), or where at least five shows are identified and half
of them are Indian or Pakistani.

- The language must be at home in the category (as above), or the title must name it:
  "Weekend With Ramesh Kannada" in a category of Hindi shows. A name proves little alone,
  so the main language of the category or the one in the title, the network, the year, the
  episodes, the server's own ID or the day must back the show. The day does when the first
  file came within three days after a show began that has the very name. The less does, the
  longer the name has to be.
- A category of many languages has no main one. A name of 16 letters or more is enough
  there when no show of another language has it: "Aai Kuthe Kaay Karte".
- Nothing may speak against it: another network where the category stands for some, and
  fewer than three of its shows are from that one, another year, files that are over 30
  days older than the show, or far more episodes than it has: half as many again when only
  the language backs it, and more than four times as many when its name is written in
  another way. A show may be older than the year of a title that holds its later seasons.
  "Bigg Boss Marathi" is no "Bigg Boss", because such shows are made anew for each
  language. Soaps are translated.
- When no show has the name in any of these ways, one whose sound has a letter more, less
  or another is taken: "Behen Darr Gayi Naa" is *Behan Darr Gayi Na*. The name needs 12
  letters when only the language backs the show, 9 otherwise, and the same numbers.
- "Bigg Boss 17" is a season of *Bigg Boss* only when TMDB has a season 17.
- One season of a show takes its description, genres, cast and pictures, as far as it has
  none, but neither its TMDB ID nor its rating and date. With the ID an app would join
  all seasons of a server to one card, and open only one of them.

The lists are kept for about a week, and nothing is compared before all are there.
`--indian-show-requests` is the most that one build may ask, about 1,100 for the first and
few for a later one; without it nothing is searched.

### Shows told by the day on which they began

A server looks its shows up at TMDB too. It passes on the first day and the description of
what it found, but the name in its own way: cut ("Self Made" for *Self Made: Inspired by
the Life of Madam C.J. Walker*), in two languages, with a word for dubbed, or with a typing
mistake. Arabic names are spelled in several ways on top of that. On 25 December 2026 some
2,500 shows had a first day and no details. `scripts/vod_first_days.py` asks TMDB for all
shows that began on such a day, named and described in the languages of the title, and looks
for the name and the description among them.

- A name agrees in any order of its words, and without the season, the year, a word for
  dubbed or subtitled, articles and the marks that Arabic may leave out. A part of the name
  or one with a typing mistake agree too when they are long enough. The description is
  compared by the words at its beginning.
- The day and the description come from one lookup by name, which can have found a
  namesake: "The Office (U.S.)" had both of the Indian one. So nothing may speak against a
  show: another country, language or year in the title, more episodes than it has, another
  network where the category stands for one, or another show in TMDB with the very name of
  the title that more people know.
- Some titles are only taken for a part of the show: one season or a later year of it, a
  title that has its description under quite another name, and a title beside another one
  of the same server and language with another name of the show. A part takes the same as
  one season of an Indian show (above), and no ID.
- The server's own description stays, because it is in the language of the title.

The lists are kept for two months, and those of this year and the last for a week.
`--first-day-requests` is the most that one build may ask. The first two or three builds
take all of their five minutes, beginning with the days that most titles share; later ones
ask little. Without it nothing is searched.

### Titles whose server names the work itself

With most titles a server sends the ID of the work at TMDB. A lookup believes it when the
name in the list is the English one or the one in the language of the work. Others stayed
without details, and often as an empty card: "PL - DOM NA WZGÓRZACH (1993)" is *A House in
the Hills*, "BG - Zavedi me vkashti (2024)" is *Заведи ме вкъщи*. On 26 December 2026 that
were 4,750 movies and 1,380 shows. `scripts/vod_own_ids.py` asks TMDB for each such work
with its names in all languages, and takes it when the name and the year agree and nothing
speaks against it.

- The ID comes from the server's own lookup by name, which goes wrong in ways that can be
  told. It takes a namesake, a short film that hardly anybody knows, the first film for the
  second, or a longer name of which the title is only the beginning. So a film needs the
  number of the title, and another work with the very name of the title and its year counts
  against one whose name or year is not quite the same.
- A name that TMDB does not have must be a translation. It has the year of the work, or one
  next to it, and stands in a folder of another language. In a folder that holds little but
  Tunisian films a work in another language is a wrong lookup, whatever the title.
- A film whose file has another length (above), and a show with more episodes than TMDB
  lists or from another network than its category, are not taken.
- Titles that could not be told apart on one card take only what describes the work, and no
  ID: the seasons of a show, "[Part 1]" and "[Part 2]" of a film, and the pieces of a fight
  night ("Early Prelims", "Prelims", "Main Card").
- The server's own description stays, because it is in the language of the title.

`--own-id-requests` is the most that one build may ask. Shows come first, and before all
others the titles that have neither a picture nor a text. The first three builds take all of
their five minutes; later ones ask little. Without it nothing is searched.

### Titles that hold several names

"Golden Boy (Yalı Çapkını)", "بیگانه : زمین / Alien: Earth", "The X-Files (US)" and "فيلم باب
الحديد" (the film *Cairo Station*) are one or two names and something else, and TMDB finds nothing
under the whole. A code in front such as `LAT` or `AF` could be a part of the name, so the usual
lookup wants a TMDB picture as proof and doesn't even search without one. On 26 December 2026 some
9,000 titles had no details for one of these reasons. `scripts/vod_title_names.py` takes a title
apart and asks TMDB for the works of each name: with the year first, then without, in the language of
its letters and in that of the category.

Many works share a name, so something has to speak for the one that is taken.

| What the title has | What it needs besides |
|---|---|
| one of the work's own pictures, in any language: the server looked it up at TMDB too | the year, at most one off, or the name (see below for another year) |
| the work's own description (shows) | the same |
| two names of the work | the year, at most one off or not given, and no second work that has both |
| one name and the year | the work is the only one of that name and year, or has 20 votes and ten times those of the next, or is the only one in the language of its category. The name says enough, as for copies (above), or the work is one that a server would have: with 50 votes, or in the language of the title or its category |
| one name without a year, or a year that is one off | the work is the only one of that name, and the name says enough |

- The server's own lookup goes by the name too, and finds a namesake here and there: "Sleepy
  Hollow (1999)" has the picture of *The Legend of Sleepy Hollow*. So a work of the very name and
  year that more people know goes first, and what the server says about the other one is dropped.
- The picture of a work from another year counts only when the name agrees and the work has 50
  votes, a name of 15 letters or the language of the title or its category. "Fatwa (2022)" from
  India has the picture of a film from Tunisia.
- A name alone is not enough when the title names another country, when the work came out more than
  30 days after the server got the title, when the file runs much longer or shorter, when the
  episodes of a show in the same language don't fit, or when a category that holds the titles of one
  year ("2026 رمضانك مصري") would get one of another time. A show whose name says too little is taken
  when its seasons are as long as those on the server.
- "1970" stands for no year when nothing of that year fits. Some lists write it where they have none.
- A number that the work's name lacks is another part ("The Mission 3" with the picture of *The
  Mission*), unless the year is the work's own. The last number of a show without a year counts its
  seasons: "Bigg Boss 18" is looked for as *Bigg Boss* too.
- An app joins all titles with one ID to one card and opens only one of them. So pieces of a fight
  night ("Prelims", "Main Card", a single fight), parts with one picture ("Vol 1" and "Vol 2") and
  seasons of a show take the description, genres, cast and pictures, and no ID, as a season of an
  Indian show does (above). A movie called "Part 2" is asked for only when it has a TMDB picture.
- A work for adults is never given in this way, and titles that their server marks so are not asked for.

Titles with a picture come first. `--title-name-requests` is the most that one build may ask. The
first three builds take all of their five minutes, later ones ask little; answers are kept for about
six weeks. Copies of the titles found here take their details right after. Without it nothing is
searched.

### Titles that no other step finds

What is still open then is looked for like the titles of anybody's playlist
([how](ANY_PLAYLIST_TITLES.md#asking-tmdb-for-the-rest)). `scripts/vod_open_titles.py` reads the titles
as the servers write them, learns from the identified ones which languages are usual in each category,
and takes a work that is nearly certain by its name, its year, its votes, its language and the number of
its episodes.

The steps before have found nearly all that TMDB has, so here a work of which only the name agrees is a
namesake more often than in anybody's list:

- A language that is strange in the category speaks against a work, unless its name is long. "Por
  (2024)" between Albanian films is not the Tamil one.
- A language that is rare there, less than half as frequent as the usual one, needs more than the name.
  A movie has to be of the same year or the one beside it, and TMDB has to know at least 60 % of the
  category: of the African films it knows 40 %, and "Hustlers (2021)" there is not the American film of
  2019. A show has to have about as many episodes as the server, unless TMDB has barely begun to count
  them.
- A show has to be 95 % certain and not 90. Nearly half of those between were wrong.

What speaks against a name in the step above does so here too: the length of the file, a release after
the server got the title, a category of another time. A season takes the description and no ID, and
titles for adults are not asked for.

### Shows that have the episodes of a namesake

Server 1 sends neither a number of TMDB nor a year, so a lookup by name takes one of several shows that
have it. The step that compares the seasons ([above](#shows-told-by-their-episodes)) looks at shows with
more episodes than theirs has. But the wrong one can also have more: "Chernobyl" was a Russian series of
twelve episodes, and the server has the five of the famous one.

So the same step looks again at shows that were found by their name alone, if fewer than 200 people
voted for them, no year stands in the title, and the server has at least four episodes and a tenth more
or fewer than the show. Another one of the name takes the place if it has just as many episodes as the
server (to a twentieth), if it is at least 70 % certain against all others, and not far less known. On 2
January 2027 this changed 36 shows.

Both steps have a pace and a time of their own: 30 questions a second for at most nine minutes for the
movies and as long for the shows. What they don't get to waits for the next build, and the answers are
kept for about six weeks. Without a TMDB key nothing is searched.

### Descriptions in the language of the title

Details come from TMDB in English. Of works that were hardly seen abroad it often has no English
description: on 26 December 2026 these were 1,762 works with 2,202 titles, most of all French and
Danish ones. For most of them it has one in the language of the country. `scripts/vod_own_texts.py` asks for
it after all other lookups, once for each work.

- A title takes the text that its viewers can read: in the language it was brought into with a dub
  or subtitles, else in the one it was made in. A Chinese text about a film in a Dutch category says
  nothing to anybody there, so that page stays without one.
- What the server itself says about a show goes first, as before. So does an English text that TMDB
  has got since the details were asked for.

`--text-requests` is the most that one build may ask, one request for each work. Without it nothing is
asked.

### Episodes with the details of another show

A server looks up the episodes of a show by its name too. The Indian *The Family Man* of
2019 came with names, texts and pictures of an American one of 1990, the anime *Death
Note* with those of a drama of 2015. `--episode-lists` gives the build TMDB's list of the
episodes of each show (`scripts/episode_names.py` collects it), and
`scripts/vod_episode_details.py` compares the files with it. A file with another show's
details keeps its number, its length and what it needs to play. It loses the name behind the
number, the day, the text and the picture. An app then shows the name that `show-extras/`
has for it, and a picture that another entry of the show has takes the empty place.

- Only a show with as many episodes as TMDB lists is looked at, and of it only the seasons
  with as many. Otherwise the show itself may be the wrong one.
- A day is strange when it is more than 400 days away from its season and from the first
  day of the show, unless the file has the name that TMDB lists, or a season with another
  number has that day.
- A strange day alone proves nothing. Services also give the day on which another country
  saw the show. So one of these has to be true as well: a day long before the show began;
  one day in several seasons, or New Year's Day on several files, because a service writes
  the first day or year of a show on all of its files; or no file that fits the show at all,
  while the strange ones are only the first of a longer season or have an English text.

On 26 December 2026 that was the case for 924 files of 82 shows. Without the option, or
without the lists, nothing is compared.

### Titles that wait for a new lookup

A title's details are stored under its name, year, ID and picture. When a
provider sends another picture or none, nothing is stored under what it sends
now, and a build looks up only a few hundred titles. On 25 December 2026 that
would have emptied 11,610 movies of server 1 at once.

A record with the same number and name as in the last publish keeps those
details until its own lookup comes (`scripts/vod_last_publish.py`), unless the
ID or the picture it has now belongs to another work, a reviewed correction
applies, or what is stored for exactly this title doesn't hold any more. The
lookup then decides. Only a title that its picture alone had identified keeps
its details after a failed lookup, while it comes without a picture. The build
log says how many titles of each server keep them.

### A list without pictures

A provider can send its whole list without IDs or pictures for a day. On 26
December 2026 server 1 did so with the pictures of 19,419 movies. A record with
the same number and name as before then gets back what the build noted of it: an
ID that was accepted, and a picture that helps to find the details or is the
only one of the title, because TMDB has none.

### Provider language conventions

`scripts/category_language.py` reads each provider's own conventions in one
pass, without naming any provider. Between steps 2 and 4 above it uses, in this
order (for movies the category's own language words come right after 1):

1. A short code in front of titles (`DE - Avatar`, `AR - Lingaa`, `TM - Jailer`)
   when the provider puts one on at least 30% of titles. Each code is learned
   from the categories it appears in, a standard language code or market
   abbreviation, an abbreviation of a language name checked against the
   titles' verified original languages (`TM` Tamil, `MA` Malayalam), or a
   clearly dominant verified original language (`IN` Hindi). In a category that
   names no language a code can mean another one than elsewhere: `GR` is Greek
   in `GREECE [GR]` and Gujarati in `VOD - INDIA`, `BG` Bengali there. It counts
   when it abbreviates the language's name and more than half of the category's
   identified titles with that code were made in it.
2. A tag in the category name: `[DE]`, `(FR)`, `AR |`, `| NL`, `ENG`, `LAT`,
   `QC`. A provider that writes any language-only tag (`EN`) reads `AR` as
   Arabic; one that writes only country tags (`MX`, `CL`, `PE`) reads it as
   Argentina. `UK` is the United Kingdom.
3. A single-language market name (`GERMANY`, `DANMARK`, `SOMALIA`). Former
   Yugoslavia (`[EXYU]`, `EX-YU |`) is one market with three languages: a film
   made there counts as its own language, any other as its own, Serbian, Croatian
   and Bosnian.
4. The writing system of the category name (Arabic, Thai, Hebrew, Greek,
   Korean, Japanese, Indian scripts; Persian and Urdu letters are told apart).
5. For shows, the one language a category names in words: `SUN TAMIL`,
   `Hotstar Series - Malayalam`. `ENGLISH | NETFLIX` says nothing, because such
   categories hold the originals of every country. For shows nobody could
   identify, the language of at least 80% of the category's identified shows
   counts as well (`STAR JALSHA` is Bangla), unless that is English.

The category's language then combines with the verified original language:
dubbing markets (German, French, Spanish, Italian, Polish, Indian languages
...) and `DUB`/`مدبلج` labels publish the local language; subtitling markets
(English, Dutch, Nordic, Greek, Bulgarian, Arabic ...) and `SUB`/`مترجم` labels
publish both, so `EN - Squid Game` is found by viewers of English and of Korean.
A title in a dubbing market can say itself that it was not dubbed, with the word
for subtitles in that language (`VOSTFR`, `VOSE`, `NAPISY`, `OmU`): `FR - Sardar
Udham (VOSTFR)` is Hindi and French. Elsewhere it can say that it was (`BG
AUDIO`, `DUBBING`, `Dubbed`, `مدبلج`): `BG - Josephine (2013) BG AUDIO` is
Bulgarian only, so no viewer of French is offered it.
A show nobody could identify in `TURKISH ALBANIAN SUB` is Turkish and Albanian.
Series take `provider_audio` (one language) or `provider_multilingual` (two),
never a complete list. Codes and tags for languages the lists cannot show (`IS`,
`MK`) stay `und` and are printed by the build as the queue for an assisted second
stage.

Bulgarian, Albanian, Serbian, Croatian and Bosnian came last (25 December 2026).
Beta 2.1 is the first app that lets viewers choose them. The resume lookup leaves
them out altogether, because older apps refuse a bucket with a language they don't
know.

Pakistani categories (`Pakistani Dramas`, `PK | FILMS`) say Urdu, except for
Turkish, Hindi and Punjabi works, which keep their own language. TMDB calls one
Pakistani drama in six English or Arabic, so no other original counts there.

A provider can shorten languages behind a title in its own way: `[FRN]`, `[JAP]`,
`[TAG]`. Three capital letters no standard knows are read when they abbreviate a
language's name and at least 80% of the identified titles that carry them (five
or more) were made in it.

Behind a title, `(ES)` normally names the language of that copy. A provider with
codes in front can write the country of the work there instead:
`FR - Elite (2018) (ES)` is the French copy of a Spanish show. That is so when
at least 80% of its identified titles with such a mark (30 or more) were made in
the country's language. The mark then stands for the original language of titles
nobody could identify, and `(AR)` is Argentina.

Behind a dash, `RRR - Hindi` names the language as well. A code in front goes away
first, because what follows it is the title's name: `AR - Pan (2015)` is not in
Punjabi, although its code is `pan`, and `EN - It (2017)` is not in Italian.

The eight added full-series fields are:

| Field | Meaning |
| --- | --- |
| `isMultilingual` | Whether the edition declares multiple languages, including unnamed additional languages |
| `languageListComplete` | Whether the named component-language list is complete under the available evidence |
| `languageSource` | `provider_audio`, `title_suffix`, `provider_multilingual`, `verified_original`, or `unknown` |
| `originalPlatforms` | Verified original networks/distributors; an array of `{name, type, tmdbNetworkId?}` |
| `airedEpisodeCount` | TMDB regular-season episodes whose known air date is on or before the current UTC date, or `null` |
| `serverEpisodeCount` | Distinct provider season/episode pairs from a checked inventory, or `null` when unknown |
| `episodeInventoryComplete` | Whether the current provider inventory was successfully and completely checked |
| `episodeInventoryCheckedAt` | UTC timestamp of the last successful inventory check, or `null` |

Keep the existing language-vector contract: `und` has exactly `["und"]`;
`mul` requires at least two concrete named component codes. For a Hindi original
labelled `(Multi Audio)`, use `language: "hi"`, `languages: ["hi"]`,
`isMultilingual: true` and `languageListComplete: false`. Do not add guessed
English or Tamil tracks. An explicit `(Hindi/Tamil)` edition can use `mul`,
`["hi", "ta"]` and a complete list. Unknown language remains incomplete.

For the reported examples, a verified bare *Dupahiya* is classified `hi`,
bare *Stranger Things* is `en`, and bare *Anupamaa* is `hi`. A `(Hindi)` edition
of *Stranger Things* is `hi` while its `originalLanguage` remains `en`. These
examples describe classification, not measured provider episode counts.

Each `originalPlatforms` item has a `name`, a `type` of `streaming_service`,
`tv_channel` or `network`, and optionally a string `tmdbNetworkId`. These are
verified original distribution networks, not current country-specific watch
availability. Prime Video and Netflix may be streaming originals; Star Plus
is a linear TV channel. Disney+ Hotstar/JioHotstar streaming availability is a
different fact and must not be inferred from Star Plus or a provider folder.
Unverified or not-yet-refreshed platform facts remain `[]`.

Matching removes observed provider wrappers such as `IN -`, `ENG -`, `PB -`,
language labels and `(CAM)` before extracting a wrapped or trailing release
year. Search normalization is separate from the series edition rules above. Reviewed
search-only corrections prioritize the checked records without supplying an
unverified TMDB ID or changing their display titles.

An otherwise unmatched movie with a genuine missing TMDB release date can use
a separate title/poster proof: a complete yearless search must return exactly
one exact-title movie, its current official poster must match the provider's,
and TMDB must supply neither a primary nor regional release date. Poster
collisions and supplied/rejected ID constraints still block approval. The app
receives `matched_poster` with an unknown release date; the provider's year is
only private source context. The same proof is revalidated when reusing cache.

Confident TMDB matches can add original title, overview, release information,
genres, rating, vote count, popularity, runtime, cast, directors, trailers,
artwork, and TV status and episode summary fields. Title searches require
conservative title and year agreement. Unmatched or ambiguous records remain
provider records rather than taking the closest search result.

A title has a `rating` only when at least 10 people gave one (`LEAST_VOTES`).
The app orders "Top rated" by it, and films that one person rated 10 stood at
the top. A provider's own rating is not used, because it doesn't say how many
people stand behind it. `voteCount` stays, so an app can weigh the ratings.

A title without a poster has a `popularity` only with that many votes, too. Apps
order their rows by it, and TMDB gives entries that nobody has rated a value now
and then: "Society (1973)" led the row of Pakistani movies with an empty card.

`popularity` is TMDB's number from the day the title was looked up, which can be
two months ago, and two languages of one film can have it from different days.
`popularNow` is the number of the day of the build. TMDB writes those of all
films and shows into two files every morning (`scripts/vod_popularity.py`, the
option `--popular-today`). Home orders its rows by it, and an app that has the
list order "Popular" should, too. It is absent when the files could not be read,
and for a title without a `popularity`. On 26 December 2026 the old numbers
agreed with it on 14 to 16 of the first 20 titles of a server.

When a movie has neither provider poster nor backdrop and matching reaches a
definite `no_match`, further attempts stop for that unchanged provider record.
The movie remains in the app catalog with its sanitized provider title, facts
and playback ID. This private retry decision does not add guessed artwork or
mark the movie as verified. New source identity, artwork, evidence, reviewed
corrections or matching-policy versions reopen matching. Request failures,
incomplete searches and exhausted budgets remain retryable. Series and movies
with any provider artwork keep the existing refresh policy.

Series details are fetched incrementally and keep sanitized episode IDs,
season numbers, episode numbers, and container extensions. `episodesStatus`
distinguishes a checked `available` inventory, retained `stale` data, `pending`
work and `unavailable` usable details after an attempt. An empty
episode list is not proof that a show has no episodes. When details are pending
or unavailable, the app may request that selected show's details privately
from the provider. A show with specials has the seasons 0, 1, 2 and so on. Its
server can send them as a list of lists without these numbers, and the place in
the list is the season then. TMDB's next-airing episode is display information, not
evidence that the provider can play it.

One build can read only some hundred shows per server. It asks once for those
whose language only their sound can settle, then for shows the
provider changed since their last reading, then for those that came as a bare
list, then for shows without episodes, then for the longest unread. Among the shows
without episodes those that the provider added or changed in the last 30 days come
first, and then the best known by the last publish's `popularity`. Each server has 5
minutes, and 15 while shows wait that changed or that nobody could read yet
(`waiting` in `episodeRefresh` says how many are left, `withoutEpisodes` why shows were
asked for in vain; `unclear` is an answer that names the seasons and holds no episodes, as
for 195 shows of the three servers on 26 December 2026). It also ends for a server whose answers reach 1 GiB together
(`sizeLimit`). Before, a slow server with
25,800 shows got through 550 in a build: on 26 December 2026 the episodes of 9,527
were unknown, among them 39 in 100 of the 2,000 best known. A bare list names the
episodes and says nothing else: no day, no text, no length, no picture. On 24 and 26 December 2026 one show in five of server 1
came like that, and all 90 that were asked for again two hours later told everything.
So a show is asked again in the next builds until it gave three bare lists in a row,
and an episode keeps what the server said of it before. A provider can turn
a build machine away for the whole run. So after 12 requests in a row without a
usable answer, and at the end of a run that ends in such requests, the build asks
for up to three shows it has read before. When one is answered, the other shows
are `unavailable`. When none is, the build stops asking, `episodeRefresh` in
the index says `providerRefused: true`, and every show keeps the status it had:
`pending` never becomes `unavailable` because a provider answered nobody.

Full series records have `episodes`, `episodeFiles`, and
`availableEpisodeCount`. A normal inventory is inline in `episodes`, with
`episodeFiles: []`. More than 500 episodes, or a series record that exceeds
256 KiB compressed with inline episodes, triggers separate episode shards:
`episodes: []` and `episodeFiles` holds verified artifact references.
`availableEpisodeCount` remains the integer count of published provider episode
stream records across both forms. Two quality versions of the same season and
episode count as two stream records, but one logical `serverEpisodeCount`.
Preserve the existing arrays, status values and integer field for older readers.

Do not confuse the three episode measures:

| Field | Scope |
| --- | --- |
| `episodeCount` | TMDB's declared show total, which may include episodes the provider does not offer |
| `airedEpisodeCount` | Date-based count from complete regular-season TMDB episode dates; season 0 specials are excluded |
| `serverEpisodeCount` | Distinct season/episode pairs observed in the selected server's provider inventory |

`airedEpisodeCount` is `null` if season coverage or episode dates are incomplete,
unknown or inconsistent. A count must pass the current UTC-date freshness
guard; yesterday's cached count is not published as today's count. An air date
on the current UTC date is included, without claiming that its broadcast time
has passed. This is show metadata, never provider availability or playback
evidence. Expired `nextEpisode` dates are cleared before publication.

A complete successful empty provider inventory has `serverEpisodeCount: 0`,
`episodeInventoryComplete: true` and a check timestamp. Pending or failed work
without usable prior evidence has a `null` server count, not a confirmed zero.
A stale inventory may retain its historical count and last successful check
timestamp with `episodeInventoryComplete: false`. An old cache without this
evidence stays unknown. An empty published `episodes` array alone cannot
establish either a zero count or completeness. For a pending record, the legacy
`availableEpisodeCount: 0` means no published inventory records; the app should
display the new server count as unknown.

Fetch episode files only after selecting a series or resolving its local Up
Next state. Their `file` paths are relative to the index directory. Each gzip
payload has `schemaVersion: 1`, `dataset: vod-episodes`, `serverId`,
`providerSeriesId`, `generatedAt`, `recordCount`, and episode `items`. Check the
series and server identity as well as artifact counts, sizes, and checksums.
Each episode shard has at most 500 items and 512 KiB compressed.
Combine verified shards in season and episode order. Do not interpret an empty
inline array as an empty inventory when `episodeFiles` is populated, or fetch
episode files while preparing Home previews.

`firstSeenAt` records the publisher's first observation. Provider added dates
take precedence when usable. The first complete import establishes a baseline;
it must not make an entire undated library appear newly added. Keep the
incremental publisher cache so later observations can distinguish additions
and newly available episodes.

These observation and upload timestamps describe catalog changes. They do not
establish when a show premiered. A provider library addition may be an older
work, and `lastAirDate` may refer to an episode the provider does not offer.

`lastAirDate` is the day of the newest episode that TMDB knows of, up to the day
of the build. The facts of a show are asked for every few weeks only, so the day
also comes from TMDB's list of its episodes (`scripts/episode_names.py`). A
running show's list is renewed every week and names the days ahead. A show that
began after TMDB was asked has its first day here. A show that got no file for
half a year keeps the day it had, so an app need not fetch it again. The app
counts a show as new by this day (its New episodes row, and the order Newest).
On 26 December 2026 it was too old for 282 of the 553 shows with an episode
since 15 November, and 58 new ones had none, "Harry Potter" of 25 December among
them.

### Movie release dates

A matched movie's `releaseDate` is the first day viewers of any country could
watch it: in cinemas, by streaming or paid download, on disc or on TV. TMDB's
own date is the first cinema release, or the first premiere without one, so it
can be a year late. *Melt My Heart This Christmas* aired in November 2025, but
TMDB dates it 24 December 2026, its only cinema release (Ukraine), and it led
the app's New releases that day.

The build therefore reads TMDB's releases by country for every movie New
releases can show (TMDB date in the last 365 days, or still to come) and for
older movies the provider contradicts: the name holds an earlier year, or the
movie was on the server before that date. The rules are:

- Premieres and showings whose note names a festival do not count.
- A release up to seven days before TMDB's date changes nothing. One release
  reaches the world over a few days and time zones.
- A day in a year before the one in the movie's name needs two countries, so
  that one wrong entry cannot turn a new movie into an old one.
- All copies of a movie on a server get the same date. Movies with a reviewed
  correction keep their own.
- A date only ever moves earlier. Without an earlier release, TMDB's date stays,
  also for a festival movie of 2025 that first opened in 2026.

`--release-date-limit` sets how many movies one build may ask about; 0, the
default, keeps TMDB's dates. The publisher uses 600, shared fairly between the
servers, within 60 seconds in total. New releases the provider contradicts go
first, then the newest. Answers are kept for 30 days, and movies still waiting
keep TMDB's date until a later build. The build log counts both.

## Streaming services

Verified movie and series records can carry one optional, additive `service`
object for browse-by-service screens (Netflix, Prime Video, JioHotstar, Star
Plus and so on). It is absent when the work is not TMDB-verified or nothing is
known yet; absence never means "not on any service". `schemaVersion`,
`seriesMetadataVersion` and every existing field are unchanged.

```json
"service": {"primary": "netflix", "source": "original_network",
            "ids": ["netflix", "prime_video"]}
```

| Field | Meaning |
| --- | --- |
| `primary` | Canonical service ID to group the title under; always `ids[0]`. `null` only when just `unmappedNetwork` is known |
| `source` | Why `primary` was chosen: `original_network` (series' original TMDB network), `production_company` (a streamer produced the movie and also streams it), `watch_provider` (subscription availability only), or `null` |
| `ids` | Up to 6 canonical service IDs, primary first, then subscription availability ordered by how many of US, GB, IN, CA and AU carry it |
| `unmappedNetwork` | Optional raw TMDB name of a series' original network that has no canonical ID (for example `tvN`); present only when no original network mapped |

All copies of a work (same kind and `tmdbId`), on every server, carry the same
`service`. Their details are looked up on different days, and on 26 December
2026 12,720 copies had none although another copy of the same work had one: only
the Polish copy of "Bad Day" was on Netflix, so the row "Netflix" had it under
its Polish name. The details with the most votes speak for all, because votes
only grow.

Canonical IDs, display names and kinds (`streaming` or `channel`) come from
`scripts/vod_services.py`. Mapping is by TMDB network, watch-provider and
company ID, never by provider folder names; watch-provider and company IDs are
kept only when TMDB's own name agrees. Successor brands carry their
predecessors' originals: Voot and JioCinema map to `jiohotstar`, Star+ to
`disney_plus`, CBS All Access to `paramount_plus`, Freevee to `prime_video`.
Availability is a regional subscription fact from TMDB/JustWatch and can be
stale by up to the metadata refresh interval; it never claims playback on the
provider server.

The home artifact adds `serviceCatalog` with `movies` and `series` entries, each
`{"policyVersion": 1, "services": [{"id", "name", "kind", "titleCount",
"primaryCount"}], "unmappedNetworks": [{"name", "titleCount"}]}` counted over
the whole dataset (services sorted by `titleCount`, at most 40 raw networks).
Use it to label and order service tabs without loading every shard.
`movieRows` and `seriesRows` gain a `services` container just before Browse
All; its nested rows (`id: service_<serviceId>`, `service`, `serviceKind`,
`titleCount`) hold up to 12 popular safe titles for each of the 10 largest
services. Previews copy `service`. Full browse lists still filter shards by
`service.ids` or `service.primary`.

## Movies and TV shelves

The `home` artifact contains `movieRows`, `seriesRows`, and preview records in
`items`, keyed by catalog `contentId`. Preview records omit episode arrays and
other large detail fields. Fetch full shards lazily for browsing, search, and
selected-show details. The compressed home artifact is bounded to 512 KiB;
each shelf keeps up to 20 candidates. Every known safe language has a group,
with up to 12 candidates per language group: the best known works made in it,
then dubbed ones. Featured has up to 12 candidates.

A shelf names every work once (same `tmdbId`), so 4K, dubbed and cinema copies
don't fill it with one film. In a shelf by date the newest copy stands for the
work. Elsewhere it is the copy in the shelf's language, or in the work's own
language, with the best picture, and a cinema recording only when there is
nothing else (`scripts/vod_versions.py`).

These are previews: a missing title or language in Home does not mean it is
absent from the full catalog. Load additional verified catalog data when a
selected language or Browse All needs it.

Preview records contain these common keys when present: `id`, `contentId`,
`title`, `category`, `language`, `languages`, `genres`, `adult`, `tmdbId`,
`artwork`, `releaseDate`, `rating`, and `addedAt`. Movies add `providerStreamId`
and `containerExtension`; series add `providerSeriesId`,
`latestEpisodeAddedAt`, and `episodesStatus`. Series previews also retain all
eight version 2 fields, plus `originalLanguage`, `seasonCount` and `episodeCount`.
Previews can also retain `firstSeenAt`, `lastAirDate`, and `status` from the full record. Eligible series
previews add `discoveryAvailability: {"evidence": "provider_episode_inventory",
"episodeCount": N}` for a positive observed provider episode count. This
compact evidence does not claim a playback test or include episode details.
Do not copy it into the full-record `availableEpisodeCount` field: existing
readers require the complete inline or sharded inventory with that field.
`overview` is included with at
most 500 characters. Cast, directors, trailers, complete episode inventories,
and episode-file references belong to full records.

Rows use `id`, `title`, `source`, and `itemIds`. A language container has nested
`rows`; Trending in Your Languages and New Episodes also contain `byLanguage`, a
list of up to 12 titles for each language. `source: local`
marks a device-owned shelf. Empty public `itemIds` in a local shelf do not mean
the viewer has no viewing history.

| Movies order | Meaning |
| --- | --- |
| Featured | Publisher-ranked safe titles available on the selected server |
| Continue Watching | Local unfinished movie progress joined to the current catalog |
| Trending in Your Languages | Playable trending candidates filtered by the viewer's selected provider languages |
| Newly Added | Provider added dates or post-baseline first observations |
| Language rows | Known language versions, filtered by viewer preferences |
| Service rows | Popular safe titles per streaming service (see Streaming services) |
| Browse All | Complete server movie library, subject to parental and visibility controls |

| TV Shows order | Meaning |
| --- | --- |
| Up Next | The viewer's next playable episode, calculated from local progress and available provider episodes |
| New Episodes | Newly observed provider episodes, not future TMDB air dates or series upload dates |
| New Series | Known premieres within the preceding 30 calendar days, with observed provider episodes |
| Trending TV | Safe trending series available on the selected server |
| Language rows | Known provider language versions, filtered by viewer preferences |
| Service rows | Popular safe series per streaming service or original channel |
| Browse All | Complete server TV library, subject to parental and visibility controls |

Automatic discovery shelves require `adult: false`. Unclassified titles remain
browsable under the app's parental policy. An app never converts a missing
classification into a safe default or replaces publisher fields with title-name
guesses; what a clean category vouches for is already `false` here.
New Episodes and New Series also require `episodesStatus: available` or `stale`
and a positive `availableEpisodeCount` in the full catalog. This works for both
inline and sharded episode inventories. The other automatic TV shelves also take
a `pending` show with a verified `tmdbId`, because the app loads its episodes
when the show is opened. Unavailable and empty observed inventories, and pending
shows without a match, remain in Browse All for private selected-show
resolution, rather than being promoted as available recommendations. Stale
inventory is cached provider evidence; it is not a promise of successful
playback.

The `newSeries` row keeps its schema-v1 identity and adds `dateField:
releaseDate`, `windowDays: 30`, and `availabilityEvidence:
provider_episode_inventory`. Select and sort by the show's `releaseDate`,
newest first, rather than `addedAt`, `firstSeenAt`, or provider modification
time. A complete, valid `YYYY-MM-DD` date must fall from 30 days before the
publication's UTC calendar date through that date, inclusive. Unknown dates,
year/month precision, impossible dates and future premieres are excluded.
Recent premieres can qualify even on an initial baseline import. A client
which additionally filters this row must apply the same release-date rule;
an upload-date filter can incorrectly hide a valid premiere. `newEpisodes`
continues to describe newly observed provider episodes using
`latestEpisodeAddedAt`; it does not claim a recent broadcast or premiere.
Personalization further filters the published candidates using language,
category visibility, interests, and parental settings. Hide an automatic shelf
that has no eligible titles.

Continue Watching and Up Next stay on the device. Scope their storage with a
one-way digest of server ID, normalized provider username, and household
profile ID, using `default` until a profile picker exists. Do not upload viewing
history to GitHub or TMDB. The current Android progress store retains resumable
items and removes completed entries; true Up Next also needs a bounded
per-series completion cursor so finishing an episode can advance the series.

## Small title files (`library/`)

Every ordinary list file carries the time of its publish and is cut by position,
so each publish renames all of them. Released apps check that time, so the files
stay as they are. `skytvplayer/library/` holds the same titles a second time in a
form that changes only with the titles. It is one set for every app that keeps
the lists on the device:

- Files of at most 200 titles, without a time, with only the facts that an app
  saves (no episodes). Titles are grouped by category and then by the SHA-256 of
  their ID, so a new, changed or removed title changes one file.
- One manifest per server and kind, in the form of the ordinary manifest.
  `catalogueSha256` is the checksum of the ordinary manifest of the same publish.
  An app keeps using that checksum as the revision of the catalogue, and still
  opens episodes from the ordinary files.
- `topRated` in that manifest is what the list "Top rated" begins with, best
  first, as one text: `873:278;872:9,3` stands for 8.73 for the TMDB number 278
  and 8.72 for 9 and 12 (a number is the step from the one before it). It is a
  weighted rating, (votes x rating + 100 x 6.0) / (votes + 100), because by the
  rating alone a film that twelve people gave a 10 stands before all others.
  Titles rated below 6.0 are not named: they follow by their own `rating`, and
  titles without one come last. It decides only the order; the stars an app
  shows are the `rating`. The weights can change without a new app. The numbers
  are in the manifest because they change every day, and a changed title file is
  fetched again: they cost a device at most 60 KB a day. Apps up to beta 2.0
  don't read them.
- `popular` is the same for the list "Popular", from `popularNow`: a place is 80
  times the logarithm of 1 + TMDB's number to the base 2 (80 for 1, 277 for 10,
  533 for 100). Titles below 1 are not named. They follow by the `popularity` in
  the title files, which changes seldom, so that those are not fetched again
  every day. The text is empty when today's numbers are not known: then all
  titles go by `popularity`. Apps up to beta 2.1 don't read it.

`index.json` names both manifests in `library` of each server, as `movies` and
`series`. `library.previous` names those of the publish before; its files stay
for a device that is still fetching them. `file` is a name inside `library/`.

`scripts/library_files.py` writes the files after the closures are retained
(`vod.yml`) and changes `index.json` last. `check_publication.sh` compares every
title with the ordinary lists. The feed is optional: snapshots without it stay
valid, and an app that finds no `library` reads the ordinary files. Counted on
the publishes of 23 and 24 December 2026, server 2 changed 117 to 629 titles
from one publish to the next, which is 2 to 5 MB of these files instead of 42 MB.
The full set is about 110 MB for three servers. If the movie and show part of the
site would grow over 640 MiB or 18,000 files, the files of the publish before are
left out, the ordinary ones first: a device that was still fetching them asks for
the newest list a minute later. If there is still no room, the site goes without
this feed.

The live guide is published more often than the movies and shows, beside the lists
that are online. `check_publication.sh all` therefore only asks whether those are
whole (`--published`). Were they compared with today's code, a new rule in it
would keep the live guide from being published until the next movie and show build.
The same goes for reviewed corrections: one that is newer than the lists comes with
that build, which reads the last good lists by the same rule.

## Short lists of all titles (`title-lists/`)

To find a title by its name, and the other copies of it, an app has to know all
titles of the server. The Android and Apple apps keep them on the device. The web
apps (iPhone and Mac, Samsung, LG, Fire TV with Vega) can't, and the ordinary
lists are 50 to 95 MB for a server. `skytvplayer/title-lists/` holds the same
titles in about a tenth of that: 6.8 MB for the 136,011 titles of server 3 on
30 December 2026.

`index.json` in that folder names the files, for each server as `movies` and
`series`:

```json
{"schemaVersion": 1, "generatedAt": "2026-12-30T17:30:36Z", "servers": [{
  "serverId": "server_3",
  "movies": {"catalogueSha256": "...", "recordCount": 110155, "files": [
    {"file": "server_3_movies_0.2589e34bb42a2289.json.gz", "sha256": "...",
     "compressedBytes": 1005607, "uncompressedBytes": 3702811, "recordCount": 20000}]},
  "series": {"catalogueSha256": "...", "recordCount": 25856, "files": []}}]}
```

A file holds at most 20,000 titles, in the order of the ordinary lists, each one
row of values. `fields` names them:

```json
{"schemaVersion": 1, "serverId": "server_3", "dataset": "vod-movies",
 "fields": ["id", "title", "year", "category", "adult", "poster", "extension", "rating",
            "popularity", "shard", "languages", "tmdbId", "addedAt", "originalLanguage"],
 "categories": [["120", "INDIAN | 4K"]],
 "items": [["471667", "Mr. & Mrs. Mahi (2024)", "2024", 0, 0, "https://image.tmdb.org/...", "mkv",
            5.773, 0.821, 3, "hi", 901315, 1738678283, "hi"]]}
```

- `category` is a place in `categories`, which holds the ID and the name.
- `adult` is 1, 0, or 2 where nobody knows. An app treats 2 as its own rules
  treat a title without that mark.
- `shard` is the place in the `shards` of the ordinary manifest, where the story,
  the actors and the episodes are. It is a hint: after a new publish the title
  can stand in the file beside it.
- `languages` are joined by commas, `addedAt` counts seconds since 1970.
  `popularity` has three digits and only decides the order. Every other value
  that is not known is empty or 0.

Find values by their name in `fields`, because more may follow. The files carry no
time, so one that is on the device already need not be fetched again.

`scripts/title_lists.py` writes them after the closures are retained (`vod.yml`),
and `check_publication.sh` compares every row with the ordinary lists, or beside
the live guide only that they are whole. The feed is optional: without it a web
app reads the ordinary files. It isn't on the release page
(docs/APP_RELEASE_FILES.md), from which a browser may not fetch anything.

## Android loading and cache rules

1. Show the last verified local index and home data immediately. Home must have
   a usable focus target while refresh runs.
2. Refresh the index in the background, coalesce concurrent requests, and
   avoid checking more than once per 30 minutes while active.
3. Match `serverId`, schema, byte counts, record counts, and SHA-256 before
   accepting referenced data. Enforce compressed and decompressed size limits
   while streaming, before allocating a large JSON tree.
4. Reuse verified content by checksum. Write downloads atomically and keep the
   prior verified release when an optional update fails.
5. Parse and index manifests, shards, classification, and shelves on background
   dispatchers. Never scan the library on the Compose thread.
6. Load the home artifact first. Load movie and series manifests separately;
   fetch only needed shards and artwork. A metadata error must not block EPG
   display or playback.
7. Invalidate derived indexes and personalized shelf caches when their source
   checksums change. Bound cache storage and remove unreferenced artifacts with
   a least-recently-used policy.

Resolve VOD references only within the index's trusted HTTPS origin and
catalog directory. Reject absolute URLs, credentials, query strings, fragments,
encoded traversal, symlinks in local caches, and unexpected schema versions.
The index's explicit EPG sibling references may point to `../EPG/`; resolve
these through a separate constrained rule that permits only the same repository
origin, `/skytv-epg/EPG/` prefix, and the selected server's exact
existing-format `server_N_epg.json.gz` or `server_N_metadata.json.gz` filename.
`epg.programme` retains the compatible schema v1 programme file. Do not
weaken the VOD shard resolver to accept arbitrary `..` paths.

## GitHub setup

The existing build-and-publish workflow collects inventories from all three
configured provider secret sets. It then builds `public/skytvplayer/` from the
private `.build/vod-inputs/` snapshots. No second download of the full provider
library is needed for app discovery publication.

To enable TMDB enrichment, create a TMDB account and obtain application API
credentials from its account API settings. Add either repository Actions
secret `TMDB_READ_ACCESS_TOKEN` with the API Read Access Token, or `TMDB_API_KEY`
with the v3 API key. A bearer token and an API key are alternative application
authentication methods. See [TMDB application
authentication](https://developer.themoviedb.org/docs/authentication-application).

The workflow restores and saves `.build/vod-cache/` through GitHub Actions
cache. The `server_N_inventory.json` files hold first-observation and episode
change state; `tmdb/` and `episodes/` hold sanitized enrichment caches. This
private state must never be copied into the public Pages artifact. Enrichment
is bounded per run, so a large first library fills out over later successful
runs. Default per-run budgets are 1,500 TMDB HTTP requests and 600 provider
series-detail requests, controlled by `--max-tmdb-requests` and
`--max-series-requests`. Missing TMDB credentials still permit provider-only
publication.

TMDB work shares its request budget across all six server and media-type
groups, prioritizing uncached titles before stale metadata. It uses a
30-second elapsed budget for trending and 45 seconds per group for title
enrichment. The scheduled publisher enables three metadata workers; standalone
CLI builds remain serial unless `--tmdb-workers 2` or `3` is selected. Workers
use isolated clients, deterministic cache ownership, fixed fair request quotas,
and shared request pacing/429 cooldown. All enrichment finishes before final
artifact validation and index publication. Unused quota is reported and does
not increase the total request cap. Provider episode requests share the global budget across all
three servers, with a 90-second elapsed budget per server. Individual in-flight
requests remain subject to their network timeouts. Attempted uncached TMDB
failures are cached for one day so one failing title cannot monopolize later
runs; titles deferred by a budget remain eligible on the next run. Cached
trending results older than seven days are not published as current trends.

The daily VOD workflow also supports a bounded series-facts backfill for
already verified identities. A durable cursor advances through work across
runs; failed work retains a retry state instead of permanently dropping a
title. It reuses verified identity/facts caches and shares pacing at up to
20 requests per second, including HTTP 429 `Retry-After` handling. This refresh
fills original-platform and aired-episode facts without repeating title
matching for each server copy. It does not fetch provider episode inventories
or publish current streaming availability. Unfinished facts stay `[]`/`null`
until successfully refreshed; one run does not promise complete coverage.

Before the normal app build, the workflow runs a separate release-date backfill
for Server 1 movies tagged English-only (`languages == ["en"]`) whose displayed
year is the current build year and whose full release date is missing. This
phase has its own limit of 3,000 TMDB requests and 600 seconds. It uses the same
title/year identity checks, reviewed corrections, and private metadata cache as
the normal builder. Uncached candidates are processed before stale or fresh
cache entries, with the newest provider additions first within each cache tier.
The provider's added date only controls processing order; it never becomes a
movie release date. Ambiguous matches remain unknown.

The backfill writes only sanitized private cache entries and a count summary.
The normal three-server build then consumes those entries and publishes verified
`releaseDate` values in `YYYY-MM-DD` form. The normal per-server/type request and
time allowances are unchanged. This phase does not fetch provider APIs or
publish a separate Server 1 index. It can also be run against captured inputs:

```text
python scripts/build_skytvplayer_catalog.py --input-dir .build/vod-inputs --cache-dir .build/vod-cache --backfill-release-dates server_1 --max-tmdb-requests 3000 --backfill-max-seconds 600
```

Build from already captured private inventory snapshots:

```text
python scripts/build_skytvplayer_catalog.py --input-dir .build/vod-inputs --output-dir public/skytvplayer --cache-dir .build/vod-cache --epg-dir public/EPG
```

The workflow adds `--fetch-series-details` to permit the bounded provider
episode refresh, using the existing `SERVER_N_BASE_URL`, `SERVER_N_USERNAME`,
and `SERVER_N_PASSWORD` secrets. Validate a complete three-server publication
without network access:

```text
python scripts/build_skytvplayer_catalog.py --validate-only --output-dir public/skytvplayer --epg-dir public/EPG
```

TMDB allows free use for non-commercial purposes with attribution; commercial
use requires its commercial arrangement. The Android About or Credits screen
must show an approved TMDB logo and this notice:

> This product uses the TMDB API but is not endorsed or certified by TMDB.

See [TMDB API terms and attribution
requirements](https://developer.themoviedb.org/docs/faq).

## App chat handoff

The Android project chat is implementing the reader. This brief records the
final contract for that integration:

```text
Connect SKYtvPlayer's Movies and TV Shows to the GitHub publisher database at
https://sky2135.github.io/skytv-epg/skytvplayer/index.json.
Read the EPG repository's docs/SKYTVPLAYER_CATALOG.md and the actual generated
schema before implementing. The local publisher repository is:
C:\Users\rsingh\OneDrive - Golden Windows\Work-P\IPT\EPG\last-attempt-to-correct-the-github\work\skytvplayer-vod-catalog

Use server_1/server_2/server_3, checksum-verified manifests, lazy movie/series
shards, compact home previews, last verified local caching, and private session
playback. Every VOD artifact uses file relative to the index directory; use
providerCategoryIds on shard references for category loading. EPG sibling refs
allow only the selected server's existing epg and metadata JSON files.
Map providerStreamId/providerSeriesId to existing playback models; contentId
is a separate catalog join key. Keep classification in the publisher.

Home is at most 512 KiB gzip. Rows have up to 20 candidates; every known safe
language has up to 12 candidates. Preview fields come from home_preview() and
include the eight additive series metadata version 2 fields plus originalLanguage,
seasonCount and episodeCount. They exclude episodes, episodeFiles and the
legacy availableEpisodeCount. Full series records contain
episodes, episodeFiles, and availableEpisodeCount. Large inventories use
lazy vod-episodes shards; fetch those only for the selected series or Up Next.
Check seriesMetadataVersion: 2 in the index and series manifest; schemaVersion
stays 1. Render unknown serverEpisodeCount as unknown, not 0; keep show total,
aired and server counts separate. Naming conventions classify editions and
never prove actual audio tracks or playback. originalPlatforms describes
original distribution, not current regional streaming rights.

Movies order: Featured, Continue Watching, Trending in Your Languages,
Newly Added, language rows, service rows, Browse All.
TV Shows order: Up Next, New Episodes, New Series, Trending TV,
language rows, service rows, Browse All.

Continue Watching and Up Next must use local per-server/account/profile state.
Add a bounded completed-episode cursor for Up Next; never treat a future TMDB
episode as playable. Respect adult status, parental controls, hidden categories,
and selected languages. Add TMDB attribution. Keep EPG and playback usable if
optional metadata refresh fails. Follow the project's AGENTS.md, including
Kotlin compilation, unit tests, debug APK and Android-test APK builds, then
real emulator screenshots and D-pad verification for viewer-facing changes.
The VOD index is independently published. Confirm the new series contract from
the hosted version fields and verify its Android rendering in the next beta;
do not assume a publisher update has updated the app reader.
```
