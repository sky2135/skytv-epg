# Channels named after an event

Some streams carry no channel but one game, and the provider writes the game
into the name: `03. EPL 01 | Brentford vs Newcastle United (Sat 12:30 UK)`. No
guide source knows such a stream, so its guide is made from the name.

## Reading the day and the time

`scripts/event_name_clock.py` finds every time written in a name, in any order
of weekday, date, clock and zone. `contracts/event_names_cases.json` lists
examples; SKytv reads the same file for its own reader.

| The name gives | The guide shows |
| --- | --- |
| day, clock and a known zone | `Next game: … on Dec 26, 2026 7:30 AM EST` |
| a day that is over everywhere | `No upcoming event announced` |
| a place and nothing on it: `TSN+ 96 :`, `:NBA 06`, `NHL \| 18 -` | `No Event Scheduled`, or `Event To Be Announced` for the leagues and services in `_PREFIXES` |
| anything less | the event and the provider's own words: `Paul v Doumbe (7:30 AM, date not given)` |

The place of the channel in its row is left out: `EPL 01 |`, `TH | MonoMax PL 01:`,
`WHL 00:`. A number that belongs to the event stays: `UFC 310:`, `Oktagon 99:`,
`Week 5:`. A name without any time loses its slot only when two sides follow, so
`NCAAF 01: ESPN` stays as it is.

A place is empty when nothing stands behind the colon, bar or dash that follows its
number, or before the colon in front of it (`is_empty_place`). SKytv takes such a channel
out of its lists until it has a game. `NCAAF 04` and `GB DAZN 26 (LIVE EVENT ONLY)` have
no such mark, and some services never name their games. The provider's own list tells
(`places_without_a_game`): beside `NCAAF 01 Minnesota vs Syracuse 7PM` in the same
category `NCAAF 04` is a place without a game. No `GB DAZN` channel names a game, so
nobody can know, and those keep their own name. On 26 December 2026 the three lists had
327 channels of the first kind and about 1,900 of the second.

It does not guess:

* A clock without a zone is Eastern time only for US and Canadian channels, and for the
  rows that write their place behind the game: `:NBA 01`, `:Paramount+ 07`. For the others
  [the guides may know it](#a-game-without-a-time-zone).
* A stamp such as `(2026-12-26 12:20:00)` has the clock of the service that
  writes it (`_SERVICE_CLOCKS` in `scripts/provider_event_guide.py`), read off
  games whose start is known: `PL+` 13:50 for a 15:00 kick-off in England in
  October is UTC, `AU (STAN` 00:50 for the same hour is Sydney time, `(MX) (VIX`
  12:45 for an NFL game at 1 PM is Eastern time. The others are read like a
  clock without a zone.
* `IST`, `CST` and other words with several meanings are not read.
* `11/09` is a date in September or in November unless the market says which.
* Two times that disagree give no start.
* `Bolton 12:30 Burnley 26/12` is Bolton vs Burnley. A single hour between two names
  takes the place of the `vs` when the day stands at the very end.
* `Sat-Wed 08:00 UK` is a match over several days. It has a start on each of them,
  so the guide shows the provider's own words, until the name has stood there for
  eight days and the days of the match.

## A game without a day

`NFL | 11 - 1pm Panthers at Steelers` stands on a provider's list for days, and so
did `NHL | 02 - 7pm Islanders @ Bruins` on the day of the game. The guides of the
other channels know the day. `scripts/event_days.py` takes the one on which they
prove that the two teams play at the hour of the name, give or take 30 minutes:

* The clock needs a known zone, and what the name says of the day has to fit:
  `MNF 8:15pm` is a Monday, `12/26 4:30pm` the 26th.
* A better proof of a game at another hour leaves the day open. Two countries may
  show the game of Thursday evening again on Sunday at one.
* Of several such days the next one counts. Baseball teams meet at the same hour
  day after day.
* It looks from two days back to a week ahead, but not at games that were over
  before the name appeared, nor at any that are more than eight days after that.

The guide then says `Next game: Panthers at Steelers on Dec 27, 2026 1:00 PM EST`,
and the live sports feed has the channel. On 26 December 2026 this gave 37 channels
of two servers their day, every one as the leagues' own schedules have it. Of 404
channels whose day is known it found 120 with that day hidden, all of them right.
Nobody else listed the other games, and in such a case the day stays open.

## A game without a time zone

`EFL01: (CH) Bolton 12:30 Burnley 26/12` has a day and an hour, but nothing says in
which country. On 26 December 2026 server 2 had 35 such channels, one list with one
clock. The guides of other channels had 5 of the games, 4 of them at the hour of the
name in England. So the list is written in English time, and all 35 get their start.

* A list is what stands in one category under one label: `EFL01` to `EFL35`,
  `… :TSN+  11`.
* Every game is tried in the usual time zones. One of them counts when it has the hour
  of at least two games, and of twice as many as any other. A repeat or a wrong hour in
  some guide speaks for another zone now and then.
* The games that no other guide has take the zone of their list too, if the day is
  certain: the name gives the year, or is known to be new.

On that day this read every list whose zone is known the right way: ESPN+ in New York
time by 26 games to 10, Stan in Sydney time by 15 to 0. Where the vote is close, as for
one NFL list (11 to 8), nothing changes.

## A game that is shown again

ESPN+ shows the NFL games of a day again during the night, and names those
channels like all others. On 26 December 2026 the guide said "Live" at 12:30 AM
EST for a game of the afternoon before. `scripts/event_replays.py` looks each
announced game of two teams up in the guides of all other channels. The channel
shows it again when

* they prove that it was played 7 to 16 hours before (up to 48 hours in soccer,
  rugby and the American and Australian kind of football, whose teams don't
  meet again so soon), and don't prove as well that it is played at the
  announced time; or
* it is an NFL game that starts between midnight and 9 AM in New York.

Its guide then says `Next event: Replay of …` and `Replay: …` in place of
`Next game: …` and `Live (scheduled): …`, and the live sports feed leaves it
out. `eventGames` in the build's source provenance names these games, counts the
starts that were found and lists the time zones. What a proof is stands in
[the live sports feed](LIVE_SPORTS_FEED.md#played-or-only-shown-again).

## How old a name is

`(Sat 12:30 UK)` means the Saturday after the provider wrote it. Providers leave
old names standing: on Friday, 25 December 2026 the name above was still there,
six days after the game. So each build publishes `EPG/event_names.json` with
the moment it first met such a name and the last moment it was not there yet,
and the next build reads it back (`scripts/event_name_history.py`). The day
counts only when both moments lead to the same one. A name without a date that
has stood there for more than eight days is over. The file holds hashes, no
names.

A provider that does not answer a build teaches that build nothing: its names
are then the Sheet's, and its entry in the file stays as it was.

`EPG/server_N_metadata.json.gz` carries the same moment as `namesReadAt`, when
the provider answered. SKytv gets newer names between two builds. A name that
differs from the published `channelName` was not there at `namesReadAt`, and the
app reads its event from the name itself.

## Streams that change their name

A changed name can mean that the provider gave the stream to another channel,
so the Sheet's row, with its guide, facts and logo, is withheld. The stream
itself comes back in the same build as a new channel under its current name
(`channel_under_current_name`): a placeholder that the name-based steps may
connect to its own guide. Rows that were already ignored, rejected or waiting
for review stay out, and so does a stream that was adult and is not named so
today.
