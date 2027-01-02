# The movies and shows of any playlist

[The guide of any playlist](ANY_PLAYLIST.md) is about its channels. This is the other
half: the movies, shows and episodes of a list that the engine has never seen.

```
python3 scripts/title_store.py --catalog public/skytvplayer --out titles.sqlite3
python3 scripts/playlist_titles.py --list playlist.m3u --store titles.sqlite3 --out catalog
```

The first command runs once after each title build, and the second for each list. The
result has the same files as our own servers' titles, so the app reads them like those.
At the end the command says how much it read and identified, and names the largest folders
with titles that nobody knows.

Instead of `--list`, `--movies`, `--movie-folders`, `--shows` and `--show-folders` take the
answers of an Xtream server (`get_vod_streams`, `get_vod_categories`, `get_series` and
`get_series_categories`).

Our own lists don't go this way. Their build keeps its own reading of titles, because a
change there looks up every title again. What both share is everything behind it:
`build_skytvplayer_catalog.py` writes the files with all its steps.

## Reading a title

`scripts/title_reading.py` finds the name, the year, the season and the episode, whatever
stands around them: `EN ★ MaXXXine - 2024`, `D+ - Legion (2017) (US) S01 E02`,
`Der.Pate.1972.German.DL.1080p.BluRay.x264-GRP`, `Kurtlar Vadisi 1. Sezon 2. Bölüm`.

It cuts a title where a bar, a star, a dash between spaces or a bracket stands, and asks of
each piece whether it is a label: a language, a country, a service, the picture, the sound.
The rest is the name. A label that nobody knows gives itself away, because a list puts it in
front of many names. `QXA - ` in front of 200 films is a label, and `Rebel Moon - ` in front
of one is part of its name. So no provider's code stands in any table.
The same goes for words in brackets behind the name. They can be a second name, as in
`Trap (Tuzak)`, and if several names have the same ones, they are none: `(Hum TV)`, `(Full Drama)`.

Some titles can be read in two ways: `IT: Chapter Two`, `PL - LEKTOR (2008)`,
`Wonder Woman 1984 1080p`. The reading keeps the other names, and the store below decides.

Many servers tell the year beside the name and not in it (`year`, `releaseDate`), mostly of shows. Then
that one counts. It is worth a lot: read with the year of the published work, 2 to 7 % more of the shows
were found in the store, and two thirds of the wrong ones were gone.

A playlist writes each episode on a line of its own. `scripts/playlist_titles.py` puts the
shows together again, also where only the folder has the show's name and the line says
`EP 02`.

## Knowing the work

`scripts/title_store.py` keeps every work of the published catalogs once, with all names that
our lists call it by: "Der Pate", "El padrino" and "The Godfather" are one. On 2 January 2027
these were 71,000 movies and 21,000 shows in a file of 116 MB, made in half a minute. A
finished list can be put into the store as well (`--catalog` again), and the next one knows
its works too.

A title is that work whose poster or TMDB number the list gives, if the name or the year
agrees. Otherwise the name and the year decide, then the number of episodes. A name without
a year counts if only one work has it, and it is long or that work widely known. Two works
of the same name are told apart by what the folder holds: "Beast (2022)" between Indian films
is the Tamil one, and "About Face" between the shows of ITV is the comedy that ITV made. A
short name needs its article, because "Ride" is not "The Ride", and a folder of documentaries
holds no feature film of the same name. A show can't have more episodes than there are, unless
TMDB has barely begun to count them: it knows one episode of many Pakistani shows that have 40.
If all that is not enough, the title stays unknown. A wrong film is worse than none.

## Asking TMDB for the rest

What the store doesn't know is looked up at TMDB, if the environment has
`TMDB_READ_ACCESS_TOKEN` or `TMDB_API_KEY` (`scripts/title_search.py`). A search gives all works
that look like a name. For 97 % of the titles the right one is among them, but seldom alone, and
often under its name in another language. So everything that the list tells is weighed:

* for a work: the same year or the one beside it, many votes, a language that is usual in the
  folder, and for a show as many episodes as the list has, or its station. A poster or a number
  that the list gives proves it nearly alone.
* against it: its name is only a piece of the title ("Dexter" for "Dexter: New Blood"), another
  article in front, a film of less than 45 minutes that hardly anybody knows, far fewer episodes
  than the list has.
* Of several films of one name and year nearly everybody means the one that is far better known:
  "Trap (2024)" has 3,000 votes, and the others of that year two or three.

`WEIGHTS` says how much each of these counts. That the title means none of the works has a weight
too, and a work is taken if all others together are less likely than one to nine. Most weights were
not set by hand but learned (`learn.py` in the project's files) from 3,200 titles of our lists which
a store without them didn't know. Those for short films and for the far better known one come from a
whole list, because 3,200 titles have too few of either.

The questions are a name with its year, the name alone, and the other ways to read the title. A
work that is at least 97 % certain ends them early. Up to three works of the name are looked at
closely, because only a work's own page has all its names, its length and the number of its
episodes. That makes about two questions for a title.

Eight titles are asked for at a time, and 20 questions a second for all of them (`--tmdb-rate`;
TMDB wants no more than about 40). After 90 minutes (`--tmdb-minutes`) the rest stays unknown
until the next time, and the same command goes on from there, because `--tmdb-cache` keeps the
answers for 45 days. So it is best to run it twice: without a key the list is ready after one or
two minutes, and with the key it gets the rest.

Titles for adults are not asked for. TMDB's search leaves such works out.

## The languages

The first of these that says something decides:

1. Words behind the name: `(Hindi)`, `[HIN+ENG]`, `Türkçe Dublaj`, `VOSTFR`.
2. The code in front: `NL - `. What a list's codes mean is learned from its folders and from
   the works behind them, as for our own lists: `TM` is Tamil where its films are.
3. The list's own attribute, `tvg-language`.
4. The folder, in the words of any language: `Cine Español`, `VOSE`, `Filme [DE]`. If nearly
   all known films of a folder were made in one language, such as in "Kollywood 2024", the
   unknown ones count as that too.
5. For a list without any code, the words of all its folders (`scripts/list_language.py`).
   "Acción", "Estrenos" and "Infantil" are Spanish, so its "Netflix" and "4K" are Spanish as
   well. English words prove nothing, because lists for everybody use them.

Subtitled copies and countries that don't dub keep the original language first, as in our
own lists. A copy that calls itself dubbed loses it: `BG - Josephine (2013) BG AUDIO`.

## Titles for adults

The rules of our own lists hold: the folder's name, the work itself, and a title of a folder
that vouches for nothing stays hidden. Other lists mark such titles elsewhere as well, so
these count too:

* words in front of or behind the name: `XXX | `, `18+`, 🔞, `Dla dorosłych`
* the attributes `adult` and `parent-code` of a playlist
* folders in some 30 languages (`scripts/adult_folders.py`): `Взрослые`, `Film adulte`, `成人`

`18+` also stands on ordinary films that are not for children. A work that is known decides
about it itself.

## The owner's login

The address of a stream holds it. Only its number, its kind and its ending are read, and a
picture from the provider's own address is left out. Neither the files nor an error message
have any of it.

## What was measured

On 2 January 2027 with the lists that were published the day before, on a computer with four
processors.

**Layouts.** 1,540 movies and 1,376 shows in 22 languages were written in 71 ways that
providers have. The name was right for

| | reading of our own lists | this reading |
| --- | --- | --- |
| movies, 35 ways | 57 % | 99.9 % |
| shows, 18 ways | 37 % | 99.8 % |
| episodes, 18 ways (show, season and number) | 52 % | 99.8 % |

**The same list in eight layouts.** 5,607 movies and 1,287 shows of server 3 were written with
stars, bars, square brackets, flags, colons, with the language behind the name, with the
language only in the folder, and as file names. In the first six ways the same work was found
for 99.6 to 99.9 % of the movies. With the folder it was 98.5 %, and with file names 97.0 %.

**A list that nobody has seen.** Each of our three lists was read with a store that knows only
the other two, and compared with what is published for it.

| | found in the store | of these another work than published |
| --- | --- | --- |
| movies of servers 1, 2, 3 | 65 %, 74 %, 54 % | 0.2 %, 0.3 %, 0.5 % |
| shows of servers 1, 2, 3 | 54 %, 63 %, 52 % | 0.8 %, 0.8 %, 0.4 % |

The languages were the same for 96 % of the movies found on server 2 and for 99.6 % on server
3. Where they differ, most name one of the two languages more or less.

**Time.** Server 2 as a playlist of 485,000 lines took 84 seconds and 1.5 GB of memory, and
server 3 with 746,000 lines 150 seconds and 2.4 GB.

## What it doesn't do

* It can't know what no list of ours has. A quarter to nearly half of a new list's titles
  need TMDB, mostly films that only one language's viewers watch.
* A Greek and a Gujarati list both write `GR`. If a list has too few films of such a code, the
  code keeps its usual meaning.
* A list that hides a show's episodes in folders of seasons ("Season 1") without the show's
  name can't be read.
* It doesn't ask the provider for anything. A server's list names its shows without their
  episodes, so these shows get texts, pictures and languages, but no episodes.
