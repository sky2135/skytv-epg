# Sources that list their programmes at the wrong time

Three kinds were found in EPGShare. All are corrected in every build, right after
the EPGShare rows are read and before any channel is connected to a guide:

* beIN's Middle East listing, all IDs that end in `.bein`, with an error that
  changes daily (`scripts/source_clock.py`, the next three sections);
* listings with a fixed error (`scripts/listing_clocks.py`);
* listings that print an evening twice and are a day late from there on (the
  same file);
* channels that came out of their listing a day late as a whole (the same file,
  the last section).

A provider's own guide with a wrong clock is found by comparing it with
EPGShare's guide of the same channel. See
[channels with an empty, short or wrong guide](GUIDE_REPAIRS.md).

## What is wrong with beIN's listing

Measured on 24 and 25 December 2026 on the 18 listings that were in use, against
the same games in 20 other sources:

* Every programme stands two hours too late. The times are Mecca times (UTC+3)
  written as UTC+1.
* On about half of the channels the days are counted from one day too early, so
  those programmes stand 22 hours too early. Which channels these are changes:
  it depends on what was on at midnight when the listing was made.
* Where a listing prints the programme that runs over midnight twice, its count
  jumps a day, and everything after it stands a day too late. This happened
  only in the English copies (`..._EN.bein`).

## How a build corrects beIN's listing

1. It takes the second copy of such a programme out and moves the rest of that
   listing back a day.
2. It compares the source's games with the starts on which at least three other
   sources agree. beIN's listings of other countries are one source, because they
   repeat a game at the same hour. The difference that most games share, leaving
   whole days out, is the clock error. At least 6 different games at 3 different
   times must share it, and twice as many as share any other difference.
3. For each channel it looks for the day. Two of the channel's own games prove
   it. Otherwise the end of its listing does: the source publishes the same last
   day for all channels. At least 3 channels with games must confirm that day
   in the same build, and nothing on the channel may speak against it.
4. A channel for which this proves nothing loses its schedule and gets a
   placeholder with `guideFallbackReason` `sourceClockUnproven`.

`sourceClocks` in the build's source provenance holds the counts.

`move_programmes(connection, channels, seconds)` is the general part: it moves
any channels by a known amount, those of a provider with `source_key`.

## When a renewed listing leaves hours out

EPGShare renews its files about twice a day. On 25 December 2026 the file of
12:39 PM Eastern Time listed half of beIN's channels only from the next day in
Mecca on, three to nine hours later. Until then 270 channels showed no
programme, though the guide of an hour before had one for each. The file of
12:39 AM that night lacked a whole day of 33 South African and 60 Kenyan
listings. And at 1:17 AM 58 listings of server 3's own guide were empty that
had their programmes at 9:39 PM.

So each build publishes what the listings it uses say about the next 36 hours in
`EPG/kept_listings.json.gz` (about 8 MB), and the next build reads that file back
(`scripts/kept_listings.py`):

* Where a listing has no programme for half an hour or longer, the older ones stay:
  before its first programme, between two of them and after the last.
* Where both listings have programmes, at least a third of the older ones must
  also be in the new one, with the same start and title. Otherwise one of the
  two stands on the wrong day, and nothing is joined.
* A listing that this build moves or takes out by one of the rules above, or
  because it shows another channel's programmes, gets nothing. The older one may
  have been the fault itself.
* The file holds EPGShare's listings as their source had them, without the hours
  that a build adds to a short one. A provider's own listing goes in with those
  hours. Its channel is recognised by the programmes that it shares with another
  listing, and a listing that is over shares none: on 26 December 2026, 6:56 AM,
  22 channels of server 3 had lost their guide that way.
* Summaries stay out of the file, except where a game's teams stand only there, so
  a kept programme has none.
* How right this is was tried on 6,886 listings that are in the files of two nights
  running. Six hours were taken out of the newer one: of the older programmes put
  there 98.4% had the hour and the title of the real ones, 0.8% another title. The
  last guide is two to four hours old, not a day.
* beIN's listings are kept to their end. A channel of theirs whose day this build
  can't prove (step 4 above) keeps the older listing, which was proven, until it
  ends. Only then it gets the placeholder.

If the file is missing or broken, the build does without it, as before.
`keptListings` in the build's source provenance counts what was kept, for beIN
`bridgedChannels` and `bridgedProgrammes` in `sourceClocks`.

## Listings with a fixed error

EPGShare joins the listings of many websites. The addresses of the pictures
show which channels come from the same one. On 25 December 2026 four of them
stood a fixed time off, on every channel that can be checked:

| Listing | Error | Confirmed by |
| --- | --- | --- |
| mts.rs (Serbia) | 1 hour late | 44 of 47 channels |
| zee5.com (India) | 5 h 30 min early | 2 of 2 |
| france.tv | 1 hour early | 5 of 5 |
| mytv.com.vn (Vietnam) | 13 hours late | 10 of 10 |

`WRONG_LISTINGS` holds where to look and the error to expect, not a promise:
a build moves a listing only when at least two channels, and 80% of those that
can be compared, show the same error in that build. If the website is
repaired, the correction stops by itself.

No other listing at EPGShare has Vietnam's channels, so there the titles prove
it (`named_hours_late`): "Bản tin 9h" is the news of 9 AM and stood at 10 PM.
EPGShare writes Vietnam's local times under its own American zone. Its file ends
with that day in Vietnam, at noon Eastern Time, and the
[second guide source](SECOND_GUIDE_SOURCE.md) goes on from there. India's channels
that name the morning help in the same way ("Namaz-E-Fajr", the prayer at dawn).

### A list that nobody knew to be wrong

A build reads only the 5,400 channels of EPGShare that our lists use. On 1 January
2027 that was too little: of zee5.com's channels it could compare one, two are
needed, and so eleven Zee channels stood five and a half hours early again. Nobody
had looked at the other listings since December either.

The daily job of the [second guide source](SECOND_GUIDE_SOURCE.md) has all 28,000
channels at hand. `wrong_hours` compares every channel there with the same name
in other listings, in whatever country, by the titles that both have. A listing is
wrong when at least three of its channels, and 80 % of those that can be compared,
stand off by the same time against at least three other listings. The most obvious
one is taken first, and the rest is judged with its times put right. Channels of
it that agree with the others as they are stay where they are. That day it found:

| Listing | Error | Confirmed by |
| --- | --- | --- |
| tvmetafiles.alteox.lu (Luxembourg) | 1 hour late | 156 of 162 channels |
| `.lt` (Lithuania) | 2 hours early | 19 of 19 |
| dens.tv (Indonesia) | 13 hours late | 5 of 6 |

It writes these and the four known ones into `wrongHours` of its `channels.json`.
For 36 hours the builds go by it where their own channels are too few to tell. One
channel that contradicts is enough to leave a listing alone, because the website
may have been repaired since then. A channel of another listing in question can't
contradict: Luxembourg's had its only witnesses in Serbia's, late by the same hour.

### A single channel in a listing that is right

Some websites have the right hours, apart from one or two channels. On the same day
Serbia's Eurosport 1 and 2 stood an hour late, TRT World three hours early in one of
Turkey's listings, and Al Jazeera eight hours early in the Philippines'.
`wrong_channels` compares each channel by itself with the same name in other
listings. Many channels have other hours in some countries, so it asks for more:

- At least five websites from three parts of the world agree on the other hour, and
  80 % of all that can tell. Each has a third of its programmes at that hour. Such a
  channel has one schedule everywhere. Poland had FashionBox three hours later than
  the rest of Europe, and rightly: only Europe's websites said something else.
- Two websites are enough if one of them lists the channel for the same country.
- No website shows it as it is, and no other hour fits half as many of them. What
  comes again every few hours fits at several.
- No other listing shows half as much of it at the hours as they are, whatever it
  calls the channel. Seven countries have Daystar's evening four hours later than
  America. There 79 stations say the same as Daystar's own listing, and it stays.

A channel of a listing that was moved as a whole can have an error of its own. TRT
World stood 11 hours early in Indonesia's and not 13 hours late, so it came a day too
early once moved. There three websites are enough.

It found 14 such channels in the file of 12:40 PM that day, and the same and one more
in the one of 6:38 PM. They go into `wrongHours` under their ID, followed by the host
of their picture. Somebody who knew nothing of these rules looked 34 channels up that
were moved, single ones and whole listings', on the websites of broadcasters and TV
guides: 33 were right, none was wrong, and one was nowhere to be found.

The second source's own listings are no witnesses here. It copies some of the same
websites, with the same errors.

## Listings that are a day late from some evening on

On 25 December 2026, 58 listings of Norway's source (`.no`) broke off in the
evening of the 24th. TVNorge had "Brille" from 21:45 until 15:30 the next day.
Then the evening of the 24th came again, up to "Brille", and behind it the
programmes of the 25th under the date of the 26th. So today's guide was one
programme of 18 hours, and tomorrow's was today's. Afterwards NRK1 agreed with
Sweden's listing of it to the minute.

`repeated_day` finds this in the listing itself: at least 12 hours without a new
programme, and then at least 4 programmes that all stood there a day earlier, up
to the one that was on when the listing broke off. A channel that repeats its
programmes every day says nothing.

`late_days` proves it with the same channel in any other listing. 11 of the 58
have one (NRK1 in Sweden's, Discovery and MTV in Denmark's), all show the
programmes a day earlier, and none contradicts. Three such channels speak for
the others of their country that broke off in the same way. If more than one in
ten contradicts, only the proven ones are corrected.

On 1 January 2027 the same happened to 54 listings of Japan's source (`.jp`). It has
many channels twice, `映画･チャンネルNECO-HD.jp` and `映画・チャンネルNECO.jp`, so reading
them as one name is what proves it: ten confirm, one contradicts. Of the 45 that the
second source has as well, 43 are right on the second day since then, 11 before.

`close_repeated_days` takes the second evening out and moves the rest back a
day. `repeatedDays` in the build's source provenance holds the counts.

## Channels that came out of their listing a day late

A website's listing is read one channel after the other, and some channels come
out with every programme under the date of the next day. On 25 December 2026
that was the case for 145 of the 238 Spanish channels of one website. The King's
Christmas message of the 24th stood on the 25th on all 23 of them that show it
(La 1, Telecinco, laSexta), and on the right day on all 12 of the others
(Antena 3, Canal Sur). Which channels it hits changes from day to day: of those
in use 8 were right the evening before, and 6 that were late then were right again.

Such channels begin a day behind the others of their listing. So `late_parts`
takes each listing (ID ending and host of the picture) apart where 6 hours or
more lie between the first programmes of its channels, and judges each part by
itself. The proof are other channels that show the same programmes to the
minute, but a day earlier: the channel in another country's listing (Canal
Cocina), a neighbouring one (Caza y Pesca in Portugal) or its international
edition (Aragón TV). The names don't matter. It counts when a fifth of the
programmes are the same, and only half as many or fewer at the same time.

Three such channels in three different listings speak for the whole part, as long
as hardly any contradicts. In the whole source of that day the Spanish part was
the only one that passed (42 channels confirm, none contradicts). Among the
listings that a build keeps, 5 confirm it.

`correct_late_parts` moves the part back a day. It runs after the corrections
above. `lateListings` in the build's source provenance holds the counts.
