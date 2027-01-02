# Channels with an empty, short or wrong guide

A channel can be connected and still show nothing: the provider's own guide is
empty for it, ends in the evening, or belongs to another channel. The build
repairs that after the providers' guides are loaded, because only then it shows
which of their IDs carry programmes. Nothing here names a provider; what a list
means is learned from the list (`scripts/provider_list_profile.py`).

The order in `main()` of `scripts/build_epg_streaming.py`:

| Step | What it does | Rules |
| --- | --- | --- |
| `correct_listing_clocks` | moves EPGShare listings that stand a fixed number of hours off | [sources at the wrong time](SOURCE_CLOCKS.md) |
| `close_repeated_days` | takes out an evening that a listing prints twice and moves the rest back a day | [sources at the wrong time](SOURCE_CLOCKS.md) |
| `correct_late_parts` | moves channels back a day that came out of their listing a day late | the same document |
| `drop_borrowed_listings` | takes the programmes off EPGShare listings that show another channel's | [whose programmes a guide shows](PROVIDER_GUIDE_OWNERS.md) |
| `kept_listings.bridge` | fills hours that a renewed listing or a provider's guide leaves out with what the last guide said | [when a renewed listing leaves hours out](SOURCE_CLOCKS.md#when-a-renewed-listing-leaves-hours-out) |
| `apply_guide_repairs` | gives a channel its own guide where the present one is empty or another's | `scripts/guide_repair.py` |
| `lengthen_short_guides` | fills a guide that ends soon up to 36 hours, and moves a provider's guide that stands hours off | `scripts/guide_lengthening.py` |
| `connect_by_programmes` | lets a guide that still ends soon go on with a listing under another name, and gives a channel its own listing where the provider sends another channel's | `scripts/same_programmes.py`, `scripts/guide_lengthening.py` |
| `connect_west_feeds` | gives an American channel's West feed the guide of its own hours | `scripts/west_feeds.py` |
| `take_second_source` | gives channels that EPGShare has no listing of one from Open-EPG | [the second guide source](SECOND_GUIDE_SOURCE.md) |
| `drop_doubled_programmes` | takes out programmes a guide lists twice | `scripts/doubled_programmes.py` |

The counts stand in the build's source provenance under `listingClocks`,
`repeatedDays`, `lateListings`, `borrowedListings`, `keptListings`,
`guideRepairs`, `lengthenedGuides`, `guidesByProgrammes`, `westFeeds`,
`secondGuideSource` and `doubledProgrammes`.

## A guide that is empty

A guide counts as empty when it has no programme now or within six hours, or
only one. Two episodes of a show are two programmes: `The Price is Right` shows
nothing else all day. The second one may be weeks away: a team's guide says
`Next game: Buffalo Bills at Miami Dolphins` until that game. A title such as
`Channel No Longer Available` is none; the source lists it when one cable
company has dropped the channel. Then the build tries, in this order:

1. the same guide under another spelling of its ID (`Rai1.it`, `Rai.1.HD.it`),
2. the guide of the same name in the channel's own country, also where the
   provider shortens or joins words (`NATGEO WILD`, `24 AR`;
   `scripts/shortened_names.py`),
3. the station's guide by its call sign or its city,
4. the network's guide, where the name says that a station carries it
   (`US Court TV (KSWB)`),
5. the guide of another entry of the same channel in the same list,
6. the guide under another name of the channel, or of the guide that is empty
   (`EPIX` is MGM+, `Sony.Entertainment.Television.in` is SET;
   [how it is known](GUIDE_CONNECTIONS.md#names-of-yesterday)).

The same check as for every connection applies: something must be on now and
more must follow. If nothing passes, the row stays as it was. Of India's two
listings of one channel the one with titles in Latin letters is taken.

A provider's own ID can be wrong, so step 1 asks whether it names the channel.
It is a second witness, and may differ more from the name than a listing that
is found by chance (`scripts/own_guide_ids.py`): general words (`TV 2`), a
missing 1 (`TVM 1` under `TVM.mt`), one misspelled word (`SKY CRIM`), initials
(`ID`), more words in the ID (`BBC EARTH` under `SonyBBCEarth.in`), and words
that the list writes otherwise for three or more channels of the country: `OTE`
where its IDs say Cosmote. The build learns those from the list itself. A name
that says more than the ID is another channel (`AAJ TAK TEZ`), or another
edition (`ZING EU`).

Every guide that could be needed is asked for before EPGShare is read
(`learned_list_connection_ids`), because the big list is read only once.

## American stations

One station sends several channels: KYUR's main one is ABC, its second one CW.
Lists write both as `US ABC 13 (KYUR)` and `US CW 13 (KYUR)`, and both used to
get ABC's programmes.

The network a guide shows is learned from the programmes of the same build:
what many stations of one network list, and hardly any other's, is that
network's own. Affiliations change, so no table says what a station shows. With
that

* a channel gets the guide of its own station, and of the station's channel
  that shows the named network;
* a channel whose network is on none of the station's guides gets a
  placeholder, if the list also has the station under the network it shows
  (`guideFallbackReason` `stationsOtherChannel`);
* a station that shows none of its named network's programmes has left it. Its
  guide isn't given to more channels. Existing connections stay, because it
  can't be told whether the stream followed the network or the station.

Many names have no call sign, or no network:

* `USA - FOX 2 SAINT LOUIS` is KTVI, because another list writes `US FOX 2
  (KTVI) St. Louis`. Network, number and city must fit, and only one station.
* `LAT - TELEMUNDO MIAMI` has no number either. It is WSCV, because every name with
  Telemundo and Miami, or one of Miami's suburbs, says so (`_SUBURBS`). Where the
  names give two stations, as for ABC in Columbus, Ohio, and Columbus, Georgia, it
  gets none, and PBS never: a city often has two of its stations. One wrong letter
  is read over (`SAN FRANSISCO`).
* A list that names no call signs at all has nobody to learn from. For that,
  `config/american_stations.csv` holds what the large lists say: network, number
  and city with the call sign of the station, once with its number and once
  without. The names of the lists go first. Where two cities of that name have the
  network, the name without a number is left out (`ABC PORTLAND`). If the
  programmes show that the station left the network, and the table's station has
  it, that one is taken. The networks' own programmes are learned from these
  stations as well, so a list of twelve names knows them like one of ten thousand.
* A city in Mexico at the border receives the stations of its American neighbour: `(MX)
  (IZ) ABC Aereo (Tijuana)` is San Diego's KGTV. Ensenada belongs to San Diego as well,
  Mexicali to Yuma, Nogales to Tucson and Ciudad Juárez to El Paso. `ABC (Victoria)` stays
  empty, because nobody there receives one.
* Public television has the name of its state or its area: `PBS Arkansas` is KETS,
  `Blue Ridge PBS Roanoke` is WBRA. These names stand in the same table.
* `KTLA 5 Los Angeles` and `Reno, NV KNSN IND 21` name one call sign among other
  words, without brackets. A channel in front of it counts more: `Court TV KYAZ`.
* `7NEWS BOSTON (WHDH)` and `CA-F | WSBK` name the station alone. Without
  brackets nothing but the station's own city may follow, so `WAVE TV` is no
  station.
* `US Court TV (KSWB)` is Court TV on one of KSWB's side channels, not KSWB. It
  gets the network's guide. A name that stands in front of two or more call
  signs is such a network. A few stations show one all day (`MeTV (KYAZ)`); then
  at least half of the network's titles stand in the station's guide too, and
  the station's guide is the right one.

## West feeds

American channels are sent twice, and the West feed shows everything three
hours later. EPGShare lists some West feeds under an ID of their own
(`TNT.HD.(Pacific).us2`); lists name many more (`US TCM (West)`). Such a channel
gets its own listing, else a copy of the East listing three hours later, under
the ID that EPGShare would give it (`Turner.Classic.Movies.HD.(Pacific).us2`).
The East listing is found by the channel's name, by the guide the West feed has
now, or by the guide of the list's East feed.

On 25 December 2026 all 43 American channels with both listings that could be
compared stood exactly three hours apart. Four more channels had a short West
guide of a provider: all 24 programmes in them stood three hours after the East
listing. Canada's pairs stood zero, one or two hours apart, so nothing is
copied there.

* What is live is on at the same moment on both coasts. A listing with a
  programme marked live, or with news, sport, weather or shopping in more than
  a tenth of its hours, isn't copied. No list of channel names is needed.
* A guide the West feed already has is replaced only when it is empty, is the
  East listing itself, or proves to show the East feed's hours: at least 80% of
  its programmes start with the East listing, and clearly more than three hours
  later.

### A channel that runs one hour later

`UK: Comedy Central +1` shows everything Comedy Central shows, one hour later.
Without a listing of its own it gets a copy of the first channel's, moved by an
hour, under an ID with `.+1.` in it (`ComedyCentral.+1.uk`). This holds in every
country and for live programmes too, because the whole channel is sent again; only
channels for news and sport are left out. In `DISCOVERY+ 1` and `CANAL+ 1`, plus
and one are parts of the name.

When the first channel is found only under another name, the register of channels
must still know its second feed (`TodaysNames.sent_again`, from the register's
`feeds.json`). Syfy is Sky Sci-Fi today, but Syfy +1 closed with the old name, so it
gets no copy. Horror Channel +1 lives on as Legend Xtra +1, which
`config/channel_names.csv` says.

## A guide that is short

Some providers send only the next 12 to 18 hours, and EPGShare's own Indian
listings stop every night. When another EPGShare listing has the same
channel and at least three programmes, and half of those that can be compared,
start at the same time under the same title, its later programmes are added.
India's second listings write the titles in other letters. There it is enough
that nine in ten programmes start at the same minute (`otherScripts` counts
them).

The same comparison finds a provider's guide with a wrong clock: at least 70% of
its programmes stand the same number of half hours away, and no other
difference comes close. That guide is moved first.

If the programmes are different, nothing is added.

### When the listing has another name

A search by name can't know that Canvas is `VRT.CANVAS` in the source, or that
the channel still sold as Animal Planet is `CTV.Wild`. For the guides that still
end soon the source is read a second time, as text (`same_programmes`, about a
quarter of a minute for two gigabytes), and every listing is compared with all
of them at once. A listing is the same channel (`guide_lengthening.twin`) when

* the two show at least 80% of each other's programmes in the hours both cover,
  at least five, with at least three different titles. A region shows most of
  its network's day, so most is not enough;
* listings that fit equally well also go on alike.

Two things keep a wrong guide from growing. When a listing carries the channel's
own name and shows something else, the present guide may be another channel's,
and it stays short (`otherProgrammesUnderOwnName`). And nothing is taken from
after a break of half a day, because a listing may go on with the wrong day
there.

The comparison also tells whose guide it is. One provider sent WGN's programmes
for Wild Earth. The channel gets the listing under its own name when that one
shows something else and the guide it has goes on with a listing whose name is
clearly another channel's (`guideOf`, `correctedChannels`). Without a listing
of its own nothing changes.

The rule was tried on the providers' guides of 24 December 2026. They were cut
at 1 AM, and the listing it chose was compared with what the provider itself
sent for the next twelve hours. Of 1,324 guides with a listing, 1,197 went on
with the same programmes, 90 with more than half of them and 37 with fewer.
Those 37 were the same channels too, except for two or three sister stations:
the listing already had the Christmas programmes.

## No timetable from a channel's name

From 25 to 28 December 2026 SGPC's channels ("PB: SGPC Sri Amritsar") had the daily
routine of Sri Harmandir Sahib as their guide, worked out from the hours that SGPC
publishes. Then the channel itself was watched. The provider sends SSTV, a Punjabi
channel from Canada, under that name: a recording of the evening prayer until 7 PM
Eastern, then SSTV's own programmes. Every hour of the guide was wrong.

A name says what a channel is called. It doesn't say that the channel shows it, or
shows it as it happens. So a channel without a listing keeps its placeholder, also
when the day of the place or person it is named after is known to the minute.

## Programmes listed twice

Some guides list a day twice, in two spellings or in two languages. When two
programmes cover the same time, one stays: the one with a description, else the
one that isn't in capitals, else the first. A long block goes when shorter
programmes fill at least 80% of it.

## How long the app's guide is

The app keeps the whole guide in memory. `MAX_APP_PROGRAMMES` holds the number
the smallest devices can carry; a server with more gets as many whole hours ahead
as fit (`app_window_that_fits`). TiviMate's file is not shortened.
