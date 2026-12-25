# Sources that list their programmes at the wrong time

Three kinds were found in EPGShare. All are corrected in every build, right after
the EPGShare rows are read and before any channel is connected to a guide:

* beIN's Middle East listing, all IDs that end in `.bein`, with an error that
  changes daily (`scripts/source_clock.py`, the next two sections);
* listings with a fixed error (`scripts/listing_clocks.py`);
* listings that print an evening twice and are a day late from there on (the
  same file, the last section).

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
   sources agree. The difference that most games share, leaving whole days out,
   is the clock error. At least 6 different games at 3 different times must
   share it, and twice as many as share any other difference.
3. For each channel it looks for the day. Two of the channel's own games prove
   it. Otherwise the end of its listing does: the source publishes the same last
   day for all channels. At least 3 channels with games must confirm that day
   in the same build, and nothing on the channel may speak against it.
4. A channel for which this proves nothing loses its schedule and gets a
   placeholder with `guideFallbackReason` `sourceClockUnproven`.

`sourceClocks` in the build's source provenance holds the counts.

`move_programmes(connection, channels, seconds)` is the general part: it moves
any channels by a known amount, those of a provider with `source_key`.

## Listings with a fixed error

EPGShare joins the listings of many websites. The addresses of the pictures
show which channels come from the same one. On 25 December 2026 three of them
stood a fixed time off, on every channel that another listing also carries:

| Listing | Error | Confirmed by |
| --- | --- | --- |
| mts.rs (Serbia) | 1 hour late | 44 of 47 channels |
| zee5.com (India) | 5 h 30 min early | 2 of 2 |
| france.tv | 1 hour early | 5 of 5 |

`WRONG_LISTINGS` holds where to look and the error to expect, not a promise:
a build moves a listing only when at least two channels, and 80% of those that
can be compared, show the same error in that build. If the website is
repaired, the correction stops by itself.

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

`close_repeated_days` takes the second evening out and moves the rest back a
day. `repeatedDays` in the build's source provenance holds the counts.
