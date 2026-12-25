# One entry per channel

Providers list one channel many times. The guide build marks the streams of a
server that are the same channel, and every app shows them as one entry. Apps
do not work this out for themselves.

`EPG/server_X_metadata.json.gz`, `streamMetadata.<stream ID>.channelGroup`:

```json
{"id": "uk:skysportsnews", "name": "Sky Sports News", "quality": "fhd", "order": 2, "size": 7}
```

| Field | Meaning |
| --- | --- |
| `id` | The channel. Streams with the same `id` on the same server are the same channel. Do not read anything into its text. |
| `name` | The name a viewer reads, the same as `displayName` ([CHANNEL_NAMES.md](CHANNEL_NAMES.md)). |
| `quality` | `4k`, `fhd`, `hd`, `sd`, or empty when the provider does not say. The last mark in a name counts: `8K - BEIN SPORTS 1 SD` is `sd`. |
| `order` | 1 is tried first: best picture, then a stream with a real guide; backups last. |
| `size` | How many streams the channel has. |

A stream without `channelGroup` is a channel of its own.

## What apps must do

- **Save stream IDs, not group IDs.** An `id` can change when a provider renames
  its labels. Favourites, history, hidden channels and a chosen source are kept
  by stream ID; find the group from the stream each time.
- **Any member counts.** A channel is a favourite if any of its streams is one.
  Hiding the entry hides every stream in it.
- **Safety first.** Apply adult, PIN and hidden-category rules to each stream
  before grouping, and never offer or switch to one that the rules exclude.
- **Check the name.** Providers reuse stream IDs. If the server's current name
  for a stream differs from `channelName`, treat it as a channel of its own.
- **One stream at a time.** Many accounts allow a single connection. Stop the
  failed stream before starting the next one; never open two to compare them.
- **Switch only on failure.** Try each source once in `order`, starting with the
  one the viewer chose. After the last one, say that the channel is not working.
- One entry per list. A channel may still appear in two categories.

## Rules

`scripts/channel_groups.py`, using what `provider_list_profile` learned about
the list. Showing a channel twice is better than joining two different ones.

Joined: the same whole name in the same country, whatever the picture quality,
spelling (`TF 1`, `TF1`; `Nova Sport 1`, `Nova Sports 1`), label style or
category. Loops of one show (`24/7: Friends`) count as channels. Small raised
letters are always a note about the stream: `NOVA SPORTS 5 ᴿᴬᵂ ˢᵃᵗ` and
`NOVA SPORTS 5 ᴿᴬᵂ ᴱᴼᴺ` are one channel. A height behind a channel's number is
its picture quality: `BEIN SPORTS 4 1080`.

Joined only inside one category:

- names that are short or general on their own (`FX`, `Sport TV 1`);
- rows whose country is unknown;
- slots for changing games (`WNBA 7`), which may carry another game elsewhere.

Kept apart: other countries, languages (`Colors Marathi`), regions (`BBC One
Scotland`), coasts (`HBO West`; plain `HBO` is the US east feed), `+1`, numbers,
source letters in brackets (`beIN 1 (F)`), the number of a spare (`M. LALIGA
(BK-2)` is not channel 2), numbered streams of one event
(`01. Festival`, `02. Festival`), adult from ordinary, and events, pay-per-view
and radio.

Two things depend on the list:

- **`RAW` and `VIP`** are a note in one category (`HBO RAW`) and part of the name
  in another (`WWE RAW`). They count as a note where at least three names of the
  category stand both with and without them.
- **Packages** (`Canal+ | Eurosport 1`, `PlayerPL | Eurosport 1`) join only if
  they have the same real guide. The same guide alone never joins two names:
  one schedule is often used for several channels.

American stations are known by call sign and network, whatever else the row
says: `US abc 7 (WABC) New York`, `US New York, NY WABC ABC 7`. The call sign
must also be in a row's real guide. Kept apart: another network or sub-channel of
the station, its news stream (`(Tubi) WAGA Fox 5 Atlanta`), and rows that agree on
neither the city nor the channel number, because one of them is mislabelled.

`contracts/channel_groups_cases.json` holds shared examples. TiviMate's XMLTV
does not use any of this and is unchanged.

Movies and shows: [VOD_VERSIONS.md](VOD_VERSIONS.md).
