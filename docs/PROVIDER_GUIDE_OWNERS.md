# Provider guides that belong to another channel, and beIN's own listing

Two rules decide which guide a channel gets when its provider's link or its
country is no help.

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
know ("AFC", "Global", "Movies") gets nothing.

The listing's times are corrected first, see [SOURCE_CLOCKS.md](SOURCE_CLOCKS.md).
Its Xtra and Max channels carry one title all day and don't pass the gate for
connections, so those channels keep their placeholder.
