# Sources that list their programmes at the wrong time

`scripts/source_clock.py` corrects the one EPGShare source that was found to do
this: beIN's Middle East listing, all IDs that end in `.bein`. It runs in every
build, right after the EPGShare rows are read and before any channel is
connected to a guide.

## What is wrong with the listing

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

No other source listed a game more than three hours before it was played. That
doesn't rule out smaller errors in them.

## How a build corrects it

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
any EPGShare channels by a known amount.
