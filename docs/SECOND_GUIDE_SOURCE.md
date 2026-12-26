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

1. It reads the published guides: a channel needs a listing when it has no
   guide, or one that ends within 48 hours. Event channels and channels that
   show the same all day are left out.
2. It reads the site's lists of names (`/merged/<country>.xml.txt`, small) and
   lets the list reader (`scripts/provider_list_profile.py`) find the listings
   that a channel's name and category point at. EPGShare's and the site's
   listings are read as one catalogue, so the same rules decide. A listing of
   another country than the category's is not taken.
3. It fetches the files of the countries with something for us, about 80 files
   and 137 MB, and takes the listings that are proven (next section).
4. It leaves out listings that show another channel's programmes, listings for
   other days, and listings with one title only.
5. It keeps `channels.json` and `listings.xml.gz` in the Actions cache
   `second-guide-v1-…`. Each live refresh restores the newest one. If there is
   none, those channels show a placeholder as before.

The site's files stay two days as the run's artifact `second-guide-site`. To
work with the same files again, start the job with that run's ID in `site_run`.
Then the site is not asked.

## Whether a listing is right

### Its clock

The files differ. On 25 December 2026 Spain's stood an hour early, Kenya's three
hours late, and Serbia's had several clocks. A name can't tell that, so every
file is proven anew each day:

* Listings of channels whose guide we know, from EPGShare or from the published
  guides, are compared with it. At least three must show the same programmes at
  the same time. They must be nine of ten of those with the same programmes, and
  three of five of all. The rest can be another edition with the same name, or
  have translated titles.
* If more listings share one other difference, the file is moved by it. Then
  the same has to hold. EPGShare's own errors are repaired before, such as
  Vietnam's 13 hours ([sources at the wrong time](SOURCE_CLOCKS.md)).
* When fewer than ten channels of the country can be compared, those with the
  same name in other countries count too, but only when they show the same
  programmes. Some of these have hours of their own, so four of five are enough.
  Cartoon Network's feed for Africa helps to prove Zambia's file.
* Nobody else lists Pakistan's channels. There `FIXED_HOURS` names programmes
  that are on at a known hour: "Good Morning Pakistan" at 9 AM, PTV's
  "Khabarnama" at 9 PM. At least two channels must have one of them at its hour,
  and nine of ten of those that have one.

A listing that another guide of the channel proves by itself follows that guide,
however mixed its file is. Of the rest of a file that is not proven nothing is
used. The log prints a few of those.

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
  Canada's, the Emirates' and Indonesia's.

A station's call sign ("WYDN-DT") says nothing about its programmes, and
`RENAMED` holds channels with two names, such as Boomerang and Cartoonito.

`is_old` leaves out a listing that was written for other days: PTV Sports has
titles such as "Game On Hai (21-11-2025)".

## In the build

`take_second_source` in `scripts/build_epg_streaming.py` runs after every other
repair ([order](GUIDE_REPAIRS.md)):

* A channel without a guide gets the listing, if something is on now, more
  follows and it goes on for another hour. Name and category must still be the
  ones the job read.
* A guide that ends soon goes on with the listing's later programmes, if both
  show the same ones before.
* A channel with a guide keeps it.

In the app's guide these schedules have keys that begin with `OPEN_EPG::`, and
their IDs end in `.openepg`. `secondGuideSource` in the build's source
provenance holds the counts.

The files reach 32 to 36 hours ahead, so these channels have a guide until the
next day's file.
