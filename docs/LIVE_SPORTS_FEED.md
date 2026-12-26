# Live sports feed (per server)

Every live build publishes `EPG/server_N_live_sports.json` beside the app
guide. It lists the sports events found in that server's guide from 3 hours
before the build to 30 hours after it, already grouped across channels, so
the app's Home "Live now" row does not have to classify the whole guide.

The file is optional for readers. Each server's `EPG/server_N_epg_manifest.json`
(and `EPG/index.json`) links it with `liveSportsSchemaVersion`,
`liveSportsFile`, `liveSportsSha256` (SHA-256 of the exact bytes),
`liveSportsBytes` and `liveSportsEvents`. Older snapshots have none of these
fields; readers must then fall back to their own guide scan.

## Envelope

```json
{
  "schemaVersion": 1,
  "kind": "skytv-live-sports",
  "serverId": "server_1",
  "generatedAt": 1797524154,
  "generatedAtIso": "2026-12-17T16:15:54Z",
  "windowStart": 1797513354,
  "windowEnd": 1797632154,
  "statusMeaning": "AS_OF_GENERATED_AT_RECOMPUTE_FROM_START_STOP",
  "counts": {"live": 26, "upcoming": 239, "ended": 23},
  "events": []
}
```

## Event

```json
{
  "id": "ev_0f2c9a4b7d1e3f5a6b8c",
  "sport": "soccer",
  "league": "EFL Cup",
  "title": "Fleetwood Town vs Everton",
  "home": "Fleetwood Town",
  "away": "Everton",
  "start": 1797535800,
  "stop": 1797548400,
  "status": "upcoming",
  "liveEvidence": "guide_live_title",
  "guideLive": true,
  "guideConfirmed": true,
  "channels": [
    {"streamId": "123", "name": "UK: SKY SPORTS MAIN EVENT FHD", "quality": "FHD",
     "guideConfirmed": true, "live": true, "start": 1797535800, "stop": 1797548400}
  ]
}
```

* `id` is `ev_` plus 20 hex digits derived from the sport, the sorted team
  names and the UTC start date. It is stable across builds and, when the
  guides name the teams the same way, across servers. Without two teams the
  title and the exact start take their place, because "NBA Basketball" at
  2:30 PM and at 5:00 PM are two games. A second game of the same teams on one
  UTC date (8 PM in New York and noon the next day) has the exact start in it.
* `sport` is one of `cricket`, `soccer`, `american_football`,
  `australian_football`, `basketball`, `baseball`, `ice_hockey`,
  `field_hockey`, `rugby`, `tennis`, `golf`, `motorsport`, `mma`, `boxing`,
  `wrestling`, `volleyball`, `handball`, `darts`, `snooker`, `cycling`,
  `winter_sports`, `athletics`, `horse_racing` or `other`.
* `league`, `home` and `away` are present only when known. A card writes the league
  behind the sport, so it is `NHL` and not "NHL Ice Hockey", without its season
  ("PL 26/27") and none for "Ποδόσφαιρο" or "SNF". It is the one that most of the
  game's sources name, on every server the same. Initials count for the name that
  they stand for ("PL", `Premier League`), and a label such as "GPR 26/27" only
  where nobody writes a name. The two teams have the
  names that the game's sources use, on every server the same. Of the names that
  two sources use, the longest says most: `South Africa vs England`, not `SA vs
  ENG` as one channel has it.
* `status` is `live`, `upcoming` or `ended` at `generatedAt`. Readers should
  recompute it from `start`/`stop` and the current time.
* `liveEvidence` is the strongest evidence among the channels:
  `guide_live_flag` (XMLTV `<live/>`), `guide_live_title` (a live marker such
  as `Live:` or `Ao Vivo` in the guide title), `guide_schedule` (a matchup in
  an ordinary sports listing, so live is inferred) or `provider_schedule` (a
  provider event channel's announced date and time, not a guide listing).
  `guideLive` is true for the first two.
* `channels` lists every stream on this server that carries the event,
  guide-confirmed and live-marked streams first, then by quality. Each entry
  has that stream's own `start`/`stop`. `quality` is `4K`, `FHD`, `HD` or
  `SD` when the channel name says so.

Events are ordered live first, then upcoming by start, then recently ended.
At most 1,000 events and 32 channels per event are published. A big game runs on
700. Each of the provider's categories gives its best channel first, then one for
each other description in it, which is another broadcast, often in another
language. So the French channel and the team's own one are not lost behind 300
local stations of ABC.

## What becomes an event

Precision comes first. A real guide programme qualifies when it is not a
synthetic placeholder, is not flagged `previously-shown`, is not dated to an
earlier season, and either:

* carries a live marker and names two sides, or a competition or sport, and
  lasts at least 20 minutes (45 minutes without named sides); or
* names two sides on a sports channel, lasts at least 90 minutes, is not a
  repeat of an earlier airing of the same matchup on that schedule, and other
  listings show that the game is played then (next section).

Live markers are the words of many languages, `(L)`, `(Direto)`, `ᴸᶦᵛᵉ` and a
`LIVE` beside two sides. A title with codes takes the names from the subtitle:
`BBL 26/27: ADS v SYT` is Adelaide Strikers vs Sydney Thunder. "2026" can be
the season that began in 2026, so it is over in July 2027, and "2026/27" in
September 2027.

A title that names several games ("NHL: TB vs. FLA • DET vs. NSH") is none of them.

Titles and subtitles mentioning highlights, replays, classics, retro,
magazines, previews, studio, news, talk, pre/post-game, documentaries or
similar are rejected, as are news channels and categories such as talk,
news or magazine. "NFL Live"-style studio shows are rejected.

Provider event channels contribute only announcements whose date and time
were decoded by the existing provider event parser. When the provider gives
no end time, a sport-specific default duration is used.

Airings of the same game on different channels are merged when the sport is
compatible (`other` fits every sport, and the three kinds of football fit each
other), the times overlap and both sides match (allowing short forms such
as `West Brom`/`West Bromwich Albion`, cricket codes such as `SA`/`ENG` and
`TOT vs BOU` for Tottenham and Bournemouth). A stream that lists a day of Test
cricket in three live parts has one airing.

## What only the description says

Many guides write "Premier League" or "Live: NBA Basketball" as the title and
keep the rest in the description. The app's guide carries titles only, and
TiviMate's rows show nothing else, so the build adds to the title what viewers
need (`sports_title_with_matchup`). This list reads the same titles.

* **Who plays** (`described_teams`), only for sports titles without two sides:
  `PL: Everton v Sunderland Coverage of Match Week 17` or
  `The Boston Celtics host the Miami Heat in NBA regular-season play`. Most
  descriptions run on behind the second name without a full stop. The name ends
  at a word such as *Coverage*, *Final* or *From*, at the league's name, in front
  of the next sentence (`v Liverpool Enjoy the greatest game`), or where it is
  said again later (`Kilmarnock v Rangers Kilmarnock and Rangers face off`). If
  nobody can tell where it ends, and when the description names a third team, the
  title stays as it is.
* **That it is live**: `LIVE coverage of Match Week 17` gives `Live: Premier
  League: Fulham v Brighton`. Only then the teams are also read from `between
  Fulham and Brighton & Hove Albion at Craven Cottage`. An old game with its teams
  would look like one that is on now.
* **That it is an old game**: `Hls Highlights of Match Week 16` gives `Premier
  League: Arsenal v Man Utd (highlights)`. `Nine presents a replay of`, or a year
  in front (`1997: Coventry City v Manchester United`), gives `(replay)`. The app
  and this list leave both out.

## A listing with only the league

"NBA Basketball" on one channel is Celtics vs Heat on the next
(`place_unnamed`). Such a listing goes to the game of the same sport at that hour
of which its description names

* both teams, or
* the arena that the game's own listings name (`From TD Garden in Boston`), or
* one team, when the league is the same.

A description that names nobody goes to the only game of its league then. When
no game fits, or several do, the listing keeps its own card. Joined listings never
move a game's start. Its end gets later when most of all its listings say so.

## Played, or only shown again

Broadcasters fill the day with old games and seldom say that they are old. Of
the listings on 25 and 26 December 2026 that only one broadcaster had, without
a live marker, nine in ten were repeats. So a listing without a marker needs
one of these at the same time (`proof_of_play`):

* another broadcaster says live;
* a team's own channel has it (`NBA-ChicagoBulls.us`), which lists nothing but
  the team's games;
* a provider's event channel announces it;
* broadcasters of two countries have it. By chance two of them can show the same
  old game at the same hour, so this counts only when fewer broadcasters had
  the game before.

A broadcaster is the first word of the guide's name: `Sky.Sport.4.nz` and
`SkySpMainEvHD.uk` are one, and beIN is one in every country, because its
channels there show the same programme. The country is the last part of the
guide's ID. `.openepg` behind it names the [second source](SECOND_GUIDE_SOURCE.md),
not a country: `SS.Rugby.za.openepg` is South African, as `RUGBY.za` is.
For a game's hours, broadcasters that
print the same description count as one: 180 stations of Fox have it from one
guide.

The guides of all servers decide together, and each list names its own
channels. On Boxing Day 2026 only beIN had Ipswich vs Brentford on server 1.

**The time.** Guides don't agree on the start: beIN's listing stood an hour
early, others begin with the build-up. The start is the one that most
broadcasters have (within 20 minutes), and of two that equally many have
within 90 minutes, the later one. The end is the middle one of those
broadcasters, and no later than the longest game of the sport. A guide decides
before the time in a provider's channel name.

**Two teams that are listed at several times play once.** The game is the
listing with the best evidence, then the one in the most guides, then the
earliest. The others are left out as repeats or wrong times: Portugal's Sport
TV 2 shows last night's NBA game in the morning. The build also reads the day
before the feed's window, which shows what is a repeat when the game itself is
no longer listed. Streams that show the same guide count once. A listing at
least 16 hours away is a second game when

* a guide calls it live, or a team's own channel or an event channel has it, or
* more guides have it than have the game, or half as many in a sport that is
  played in series (baseball, basketball, cricket, ice hockey).

An event channel that shows a game again isn't listed either, see
[channels named after an event](EVENT_CHANNEL_NAMES.md#a-game-that-is-shown-again).

## The sport

The first of `_SPORT_RULES` that fits names it. The rules know the sports the app shows in the
languages of the guides (`Košarka`, `Siatkówka`, `Хоккей`), and leagues that
name none (`NBL`, `Big Bash`). Table tennis is `other`, not tennis. Channels
with "racing" in their name mostly show horses or greyhounds (`Racing TV`,
`Sky Racing 1`, `Dubai Racing`): they are `horse_racing`, and `other_sport` in the
channel's own details, never motorsport.

A listing like `Oklahoma City vs Minnesota` names no sport. Its channel then
suggests one, which goes wrong when the same channel stands in a football and
in a tennis category. So a listing of the same two teams at the same time that
does name the sport decides. A listing at another time only turns a
contradicting suggestion into `other`: it is usually a repeat, and Home shows
every game whose sport is known.

The feed contains only stream IDs, team/competition text and the channel names
already published in the server metadata; it never contains URLs or
credentials, and the builder refuses to write one that does.
