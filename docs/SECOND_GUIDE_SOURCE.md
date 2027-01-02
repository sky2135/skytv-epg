# The second guide source

EPGShare has no listing of many channels, among them most of Pakistan's,
Slovenia's, Macedonia's and Puerto Rico's. Open-EPG (www.open-epg.com) is free
and writes one XMLTV file for each of about 100 countries.
`scripts/second_guide_source.py` takes from it what our channels can use.

## The daily job

`.github/workflows/second-guide.yml` runs at 12:37 PM Eastern Time, after the
site renewed its files (8 AM to 12:30 PM). The site asks to fetch a file once a
day. The start at 6:37 PM is there for a day on which the first one failed. It
stops by itself when the site was asked on the same day already.

1. It reads the site's lists of names (`/merged/<country>.xml.txt`, small). The
   list reader (`scripts/provider_list_profile.py`) finds which of EPGShare's
   listings have the same channel, and which channels of our servers.
2. It fetches the file of each country, 106 files and about 130 MB.
3. It judges every listing by itself, whether one of our channels needs it or not:
   its clock and its programmes must be proven (next section). Listings for other
   days and those with one title only are left out too. On 1 January 2027 that
   left 27,830 of 52,057.
4. It keeps `channels.json`, with every listing and whether it can be used, and
   `listings.xml.gz`, with the programmes of those that can, in the Actions cache
   `second-guide-v2-…`. Each live refresh restores the newest one. If there is
   none, those channels show a placeholder as before.

So the job doesn't depend on what is in our lists that day: a channel that came
an hour ago finds its listing, and so does [anybody's playlist](ANY_PLAYLIST.md).

The site's files stay two days as the run's artifact `second-guide-site`. To
work with the same files again, start the job with that run's ID in `site_run`.
Then the site is only asked for files that the run doesn't have.

## Whether a listing is right

### Its clock

The files differ. On 25 December 2026 Spain's stood an hour early, Kenya's three
hours late, and Serbia's had several clocks. A name can't tell that, so the
hours are proven anew each day, for each listing by the first of these that says
something (`Clocks`):

1. **Another guide of the channel itself**, from EPGShare or from the published
   guides, if it shows the same programmes. The listing follows it, however
   mixed its file is. A published guide that came from this site proves nothing.
2. **Its name in other countries**, while EPGShare has no listing of its own that
   goes on. The same programmes at the same minute there are no coincidence: of
   3,005 listings whose hour is known otherwise, 2,997 were right. Another hour
   alone says little, because it can be a feed of its own: Mediaset Italia is 12
   hours later in Australia, and nine countries had BBC World News an hour later
   than Poland. It counts only if more than five listings of the file show it, and
   then 106 of 109 were right.
3. **The listings that begin at the same hour.** The site joins a file from
   several websites, and what comes from one of them mostly begins together. So
   Serbia's listings from 10 PM on 29 December were right, and most of those from
   11 PM on the 30th an hour late. At least three of those with a guide to compare
   must agree, and nine of ten, or four of five on the clock of most of the file.
   Another clock than that also needs three broadcasters or five listings: three
   of UKTV's channels stood an hour late on 31 December, and ITV1, which begins at
   the same hour, did not. If the guides of these channels don't say enough, names
   in other countries count too.
4. **The file**, while that group is too small to tell and nothing in it speaks
   against the file's clock. At least three of its listings must show the same
   programmes as we know of their channels, at the same difference. They must be
   nine of ten of those with the same programmes, and half of all. The rest can
   be another edition with the same name, or have translated titles. With fewer
   than ten to compare, names in other countries count too, and four of five are
   enough. Cartoon Network's feed for Africa helps to prove Zambia's file.
5. **The site's other files**, for a file that nothing of ours proves (`Proven`). We know
   nothing of Egypt's, but 14 of its channels stand in proven files too, most of them in
   the Saudi one, and 12 show the same programmes there two hours later. So 106 more
   listings can be used since 2 January 2027. The same three listings and shares are
   needed. If more than half as many show what those files have under another channel's
   name, the file's own names can't be trusted, and it stays unused.

Two guides are compared at every half hour up to 14 hours away, and the hour at which
most fits is the right one (`guide_lengthening.hours_that_fit`). Until 2 January 2027
a listing counted as right as soon as half of it fitted, even if all of it did an hour
later. So 45 listings at a wrong hour seemed right, like U&Laughs in Britain's file, and
Spain's file had a clock on one day and none on the next. Half of a guide is still enough
for the hour that it says itself, which translated titles can hide. Any other hour needs
seven of ten programmes. A guide that fits at several hours, like a news channel's that
repeats its programmes all day, takes the clock of its group. And one that ends before the
other begins is not compared at all: India's serials are repeated in the morning, so the
last evening of Colors Marathi fitted the other guide 13 hours later.

In two scripts there are no titles to compare. Then the starts must be the same,
and they must tell something: Egypt's drama channels begin a programme on every
hour, so their listings seemed right and were two hours early. Starts that fit an
hour or two off as well prove nothing. A guide that only repeats the channel's own
name is no guide to compare with.

Few or no others list the channels of Pakistan, Thailand and China. There `FIXED_HOURS`
names programmes that are on at a known hour: "Good Morning Pakistan" at 9 AM, PTV's
"Khabarnama" at 9 PM, the royal news on all Thai channels at 8 PM, and the news that
China's stations take from the first channel at 7 PM. At least two channels must have
one of them at the same distance from its hour, and four of five of those that have one.

Nothing else of a file is used. The log prints a few of those listings, and
`clocks` in `channels.json` counts by how many seconds the others were moved.

Tried on 2 January 2027 on the 11,714 listings of the site that another guide can
judge, each time without that guide: one clock for each file was wrong for
1.6 % of those it answered and silent for 7.7 %, these rules for 1.2 % and 2.4 %.

EPGShare's own errors are put right before anything is compared. The job has all
of EPGShare at hand, so it also looks for listings there that stand at a wrong
hour, and writes them down for the builds
([sources at the wrong time](SOURCE_CLOCKS.md#a-list-that-nobody-knew-to-be-wrong)).

### Its programmes

The site gives some channels the programmes of another one: on 25 December 2026
Disney Junior Canada had those of CTV News Channel, and most Arab channels those
of a neighbour. `wrong_listings` finds them by comparing each listing with all of
EPGShare's:

* EPGShare has the same programmes under a name of this channel: right. Others
  that show them too are a simulcast or a mistake there. EPGShare's Arab feed
  proves nothing, because it has the site's fault itself.
* EPGShare has them only under an unrelated name: the listing is left out.
* The country's own list at EPGShare has them only as another country's edition,
  "Paramount.Network.(pl).cz" for the Czech channel: left out as well.
* EPGShare has them nowhere: the listing is used, except in a file in which five
  listings or more, and at least 5 % of them, were found wrong. That is so in
  Canada's, the Emirates' and Indonesia's, and in Australia's, Guatemala's and
  Thailand's.

Of such a listing only a look at its programmes tells. That was done for 780 of
them on 1 January 2027, and `config/second_guide_reviewed.csv` has what was seen:
`its own` (used from then on), the channel they belong to (left out), or `unsure`
(left out, as before). A look only settles a doubt: if EPGShare shows later that
the programmes are an unrelated channel's, the listing is left out all the same.
To add one, read its programmes in the site's file, and search the web for a
title that doesn't explain itself.

The names in Qatar's file are off by one. beIN's own website names its pictures after
another channel than the one they stand beside, and the site took those names:
`Star.Movies.2024-200x200-1.Arabic.qa` has Star World's programmes. 61 of its listings
stand in the same table since 2 January 2027, and 16 plain ones of beIN's sports channels
as right (`beIN.SPORTS.1.qa`).

America's file names stations after a network and a city (`NBC.Mobile,.AL.us`). Stations change
their networks, and the name stays: that one has had Charge!'s programmes since NBC went to
another station's second channel. 60 such listings stand in the table since 2 January 2027. To
find more, look for the network's own evening programmes: a listing with none of them, while the
network's others have them, is not that network's. A listing that is named by its call sign only
(`WSFL`) is right whatever it shows.

`copied_days` leaves out listings that print one day again and again. In Qatar's file
84 of 143 did: the page that they come from had no programmes for tomorrow, so beIN's film
and series channels got the same day for every day, three hours late. News, music and prayer
channels do have days that are alike, 22 % of India's listings and fewer elsewhere. So it
counts only where at least half of a file's listings do it, and then for those alone.

A station's call sign ("WYDN-DT", "CHLT.Sherbrooke.ca2") says nothing about its
programmes, and `RENAMED` holds channels with two names, such as Boomerang and
Cartoonito. A name in brackets counts too: "Canal.37.de.República.Dominicana.(CDN)"
is CDN.

`lost_its_letters` leaves out a listing that nobody can read. Korea's file has 231 whose
titles were read with the wrong table on the way, `吏?援ъ??`.

`is_old` leaves out a listing that was written for other days: PTV Sports has
titles such as "Game On Hai (21-11-2025)".

## In the build

`take_second_source` in `scripts/build_epg_streaming.py` runs after every other
repair ([order](GUIDE_REPAIRS.md)). For a channel that still has no guide, or one
that ends within 48 hours, the list reader looks for the listings that its name
and category point at. EPGShare's and the site's listings are one catalogue for
that, so the same rules decide, and a listing of another country than the
category's is not taken. The first of them that can be used is the one. Where the
name leads nowhere, the channel's [other names](GUIDE_CONNECTIONS.md#names-of-yesterday)
are tried: Viasat's channels in Russia are called viju today. Where several countries
of an area list the name, [they must show the same](GUIDE_CONNECTIONS.md#a-channel-of-a-whole-area).
Event channels and channels that show the same all day are left out.

The site lists American stations by network, call sign and city, side channels too:
`CW.KTVL-DT2.Medford.OR.us`. `scripts/listed_stations.py` reads these IDs, so `US CW 10
(KTVL) Medford` gets the CW and not the station's main channel, which is CBS. Before some
names it writes the country, `CA.-.Gusto.ca`. In Greece's file `CY.-.` marks Cyprus.

* A channel without a guide gets the listing, if something is on now, more
  follows and it goes on for another hour.
* A guide that ends soon goes on with the listing's later programmes, if both
  show the same ones before.
* A channel with a guide keeps it.

In the app's guide these schedules have keys that begin with `OPEN_EPG::`, and
their IDs end in `.openepg`. `secondGuideSource` in the build's source
provenance holds the counts.

The files reach 32 to 36 hours ahead, so these channels have a guide until the
next day's file.
