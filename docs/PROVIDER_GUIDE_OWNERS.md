# Whose programmes a guide shows, and beIN's own listing

Three rules decide which guide a channel gets when a provider's link, a listing's
name or the country is no help.

## A provider's guide of another channel

`scripts/provider_guide_owner.py` finds channels to which the provider linked
the guide of another channel. On the lists of 25 December 2026 these were 106
of the 675 channels with a provider guide on server 2, and 27 of 3,325 on
server 3. "SGPC Golden Temple Live" showed the programmes of PTC Punjabi Gold,
"Jamuna TV" those of Amar Bangla TV, and the sixteen NFL Game Pass channels the
games of one club each.

Different names alone prove nothing, because channels are renamed and
abbreviated. A guide is taken off only when the channel's name and the name in
the guide's ID have nothing in common, and one of these is true as well:

| Proof | What it means |
| --- | --- |
| `owner` | The list has the channel that the ID names, or another channel on this ID has its brand |
| `shared` | Several channels with different names carry this ID |
| `catalog` | The ID is one of EPGShare's, or a club's in a league listing, so it is known what it stands for |
| `country` | The channel's label names one country, the ID another one that is not next door |

These are never judged: IDs without a name (`ts943`), stand-ins
(`CheckFixtures.bossdummy`), channels named after one of their programmes,
American stations with a call sign (see `guide_repair.py`), names in other
alphabets, and guides a reviewer chose.

The channel then gets its own guide if `apply_guide_repairs` finds one.
Otherwise it shows a placeholder with `guideFallbackReason`
`providerGuideOfAnotherChannel`. `foreignProviderGuides` in the build's source
provenance holds the counts.

A guide with a similar name stays, even when it is wrong: "UK-Disney Channel" on
`DisneyChannel.ca` can't be told from a rename by its name.

## Listings that carry another channel's programmes

EPGShare's own listings can be wrong inside, with the right name. The website
behind its Arabic channels (IDs ending in `.ae`) has programmes for a third of
them. Each of the others gets those of the next channel in the website's list
that has some. On 25 December 2026 the children's channel Sat-7 Kids showed Zad
TV's Koran lessons, Rotana Clip the BBC's news, and four sports channels the
fishing trips of Outdoor Channel.

The source keeps the website's order, so it shows this by itself. The reader
(`epg_catalog_stream.py`) notes a mark of every listing's programmes, and
`scripts/borrowed_listings.py` looks at them:

* Neighbours with names that have nothing in common normally never show the same
  programmes at the same minutes. A few sister stations do. In the Arabic feed
  it was 494 of 802 listings, 62%; the next feed, Indonesia's, had 4%. A feed
  borrows when it is at least a quarter and at least twelve listings.
* A run of neighbours with the same programmes ends with the channel they belong
  to. That one keeps them, also when only its neighbours are in a provider's list.
* The feed has to prove that itself. Other feeds list the programmes of some runs
  too, under the name of one of the channels (BBC World News, France 24, Al
  Jazeera). At least two such runs, and four of five, must end with that channel.
  Otherwise the website works differently now, and only the channels that another
  feed proves are believed.

A name the feed has twice is doubtful when one of the two borrows: `One.TV.ae` is
Lebanon's and `One.Tv.ae` Dubai's, so both are dropped.

Other feeds have single listings with a name twice. `U.and.Gold.uk` lists the radio
station Gold, `U.and.GOLD.HD.uk` UKTV's channel. The channel's own +1 tells which is
right: `U.and.GOLD+1.uk` repeats the second one an hour later and nothing of the
first, so the first loses its programmes (`disowned`). Its channels then get the
other listing from `apply_guide_repairs`.

Three listings lose them because a look showed another channel's (`_SHOWS_ANOTHER` in
`scripts/station_names.py`). Two Japanese ones, for period dramas and for Japanese films,
have each other's, and the ones with `HD` in their name are right. Al Hayah Mosalsalat has
what Nile Drama showed on 2 January 2027, according to elcinema.com.

The other channels show a placeholder with `guideFallbackReason`
`listingOfAnotherChannel`, also where a reviewer had chosen the listing, unless
`apply_guide_repairs` finds them another guide. When the website learns a
channel's own programmes, the next build uses them. The runs travel in the sealed
selection (`repeated_listings_json`), and `borrowedListings` in the source
provenance holds the counts.

Known limit: a channel the website has programmes for, but doesn't list, can't be
seen. The channel before it is then taken for the owner. Of 44 runs that was the
case for four: Iraq Al Hadath, Zagros, Arirang World and ERI Radio 4.

## beIN's Arabic channels

EPGShare's listings belong to countries, except one: IDs ending in `.bein` are
beIN's service for the Middle East and North Africa. They are the file names of
its logos, and provider lists write its channels in every order.
`scripts/broadcaster_listing.py` reduces both to what tells the channels apart:

| Provider name | Guide |
| --- | --- |
| `Bein Sport HD1 1080`, `beIN SPORTS 1 (N) - SD` | `beIN_SPORTS1_DIGITAL_Mono_AR.bein` |
| `BEIN SPORTS 1 EN 4K`, `UK \| beIN Sports 1 English` | `beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein` |
| `8K - BEIN SPORTS 8 ᴴᴰ` | `logos-_beINSPORTS8_AR.bein` |
| `AR - AL KASS 1 HEVC` | `Alkass_1_EN.bein` |

A row takes part only if the list names an Arab country for it, or none. beIN
has other channels in France, Turkey, North America, Asia and Australia, and a
row from there never gets this listing. A name with a word the listing does not
know ("AFC", "Global") gets nothing.

Its films, series and dramas (`beIN Movies 1` to `4`, `beIN Series 1` and `2`, `beIN
Drama`) have empty listings there. The second source's Egyptian file has them, two hours
early, which its daily job [puts right](SECOND_GUIDE_SOURCE.md#its-clock). Lists call the
film channels by number or by kind: Premiere is 1, Action 2, Drama 3, Family 4. Turkey has
beIN Movies and Series of its own, so a row without a number that names no country gets
nothing.

The listing's times are corrected first, see [SOURCE_CLOCKS.md](SOURCE_CLOCKS.md).
Its Xtra and Max channels carry one title all day and don't pass the gate for
connections, so those channels keep their placeholder.
