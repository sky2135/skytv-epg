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
| anything less | the event and the provider's own words: `Paul v Doumbe (7:30 AM, date not given)` |

The place of the channel in its row is left out: `EPL 01 |`, `TH | MonoMax PL 01:`,
`WHL 00:`. A number that belongs to the event stays: `UFC 310:`, `Oktagon 99:`,
`Week 5:`. A name without any time loses its slot only when two sides follow, so
`NCAAF 01: ESPN` stays as it is.

It does not guess:

* A clock without a zone is Eastern time only for US and Canadian channels.
* A stamp such as `(2026-12-26 12:20:00)` has the clock of the service that
  writes it (`_SERVICE_CLOCKS` in `scripts/provider_event_guide.py`), read off
  games whose start is known: `PL+` 13:50 for a 15:00 kick-off in England in
  October is UTC, `AU (STAN` 00:50 for the same hour is Sydney time, `(MX) (VIX`
  12:45 for an NFL game at 1 PM is Eastern time. A service that is not listed
  there gets no start.
* `IST`, `CST` and other words with several meanings are not read.
* `11/09` is a date in September or in November unless the market says which.
* Two times that disagree give no start.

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
