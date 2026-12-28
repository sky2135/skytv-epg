# Live channel enrichment

The daily publication joins active channel identities to the public iptv-org
channels, feeds, countries and logos catalogs. Joins require exact names,
aliases or channel IDs and reject conflicting country editions. Broadcast
languages come from feed evidence or explicit provider language labels.
Country alone does not establish a language. Unknown values remain unknown
when the available evidence is ambiguous; manual and locked values remain
authoritative.

Automatic language inference uses channel identity and feed evidence, excluding
provider category banks. A Tamil or Marathi category does not establish the
audio of a named English movie channel. Exact primary names take precedence
over ambiguous aliases, and conflicting named feeds, markets or EPG IDs are
withheld. Reviewed broadcaster facts in `config/channel_metadata_facts.json`
fill supported gaps and correct the specific audited genre errors. Regional
or dubbed-feed disagreements remain unverified instead of inheriting a
different country's language or branding.
The logo conflict check also recognizes a unique registry identity expressed
by a source ID's normalized name and country, such as `STAR.PLUS.HD.in`.
This check can reject a conflicting image; it never assigns a schedule.

`EPG/server_N_metadata.json.gz` remains schema v1. Enriched rows include
`metadataEvidence` with the source, channel ID, method and changed facets.
Every row includes `logoProvenance`: image kind, identity source/match,
imageStatus and brandVerified. A reachable image is separate from a reviewed
brand identity. Generated category artwork and portraits are identified
explicitly. Permanent failed image checks are withheld; temporary network
failures remain visible as unverified. Image checks are bounded and cached,
so some URLs can remain unchecked until a later refresh.

## Channels in another language among the English ones

A folder such as `US | NBC` or `CANADA | TV` is English for the app, and all of
its channels are shown to viewers of English unless the guide knows better. The
word `Spanish` or `French` in the name always told it. In the folder of an
English-speaking country the guide also reads, in this order:

1. The language in its own word, `US History en Español`, or alone in brackets,
   `US PolSat News (Polish)`. `Polish` without brackets can be a nationality.
2. The code in brackets behind the country that sells the channel:
   `CA (FR) Canal D`, `US (CN) CCTV-4`. `US (PA)` is Pennsylvania and says
   nothing. Lists file CGTN, NHK World, All TV, TLN and EWTN by where they come
   from, so their code doesn't count.
3. The network, in the United States and Canada: `US NBC (KVDA) Telemundo` and
   `US ESPN Deportes` are in Spanish.

In other folders these signs stay unused on purpose. The app decides about a
folder without a language in its name by the channels whose language is known,
and versions up to 2.3 close it to everybody else from three such channels on.
Eleven games "en Español" would have closed `SPORTS | ESPN+` with its 1,200
channels, and eight Portuguese channels `DSTV | DOCUMENTARY FHD`. Before such a
rule changes, try it in the app with whole lists.

An event's name tells what is on: `French Open Round 2`, `Punjab Kings vs Delhi
Capitals`. There a word counts only where the name uses it as the language:
`(in Spanish)`, `French Commentary`, `HIN: India vs Australia`. Languages of
subtitles never count.

On 26 December 2026 this changed 462 of 54,356 channels: 447 got a language, and
269 of them left the lists of viewers of English. 15 events lost a language that
was none, which opened `SPORTS | K+` to them. Two fresh Claude agents read 80
channels of a wider version of this rule and the 15 events, without knowing the
rule. They found one mistake, All TV, which is repaired.

## Channels for adults

`contentRating` `adult` hides a channel from everybody who hides adult titles.
`scripts/adult_channels.py` decides it from the folder, the channel's name and
its guide ID, each read by itself:

- Words such as `XXX`, `18+` and `erotic`, and "for adults" in more than 20
  languages (`Для взрослых`, `ADULTOS`, `Yetişkin`, `للكبار فقط`), also with
  letters of another alphabet in between (`Рorn`).
- Stations whose name is no other word: `Carib PlayboyTV`, `Dorcel`, `Barely Legal`.
- A station whose name is an ordinary word (`Carib Venus`, `(AR) Claro VENUS`)
  counts when a folder for adults has a channel of this very name and the
  operator in front of it, not a country, stands on at least two more channels
  for adults outside such folders. Pakistan's Venus, Peru's Latina and Israel's
  HOT stay ordinary channels.

`Adult Swim`, `Pop Adult`, `Sky Sport+ 18` and an `Adult Kickball Tournament`
are not for adults. The register's mark for such stations counts as well, and
so do the folders of movies and shows with these words.

On 26 December 2026 this changed 12 of 54,356 channels: 11 stood in ordinary
folders and were visible to everybody, and an ESPN channel had been hidden
since a kickball cup. A fresh Claude agent read the 12 among 100 others without
knowing the rule and judged all of them the same way. On the 28,248 names of
the guide source the words find 193, all of them stations for adults.

`classification.confidence` decides whether the app acts on it. The app hides
and locks a channel for adults, and keeps it out of Search, from 0.9 on. A row
carries the lowest confidence of all that is known about it, and `Carib
Penthouse` had the 0.78 of its country, so parental control did not reach it.
`with_certainty` gives 0.97 to every channel whose folder, name, reviewer or
operator says that it is for adults. What only the channel register says keeps
its own confidence, because that also names ordinary stations (`Canal Brasil`,
`OSN Movies Premiere`). A stored `adult` gives way when the channel's own name
says another kind: `(US) ESPN PLAY 13` had kept it since that kickball cup.

On 26 December 2026 this raised 23 channels, 16 of them in ordinary folders. A
fresh Claude agent read them among 40 others by name and folder only: it called
all 23 channels for adults, and the ESPN channel an ordinary one.

## Religious channels

The app shows a channel with the genre `religion` under "Religious", asks its
`religions` which faith it belongs to, and hides all of them from a viewer who
picks "None" among the faith channels. `scripts/faith_channels.py` decides both:

- **Words** of the folder, the name and the guide ID: `gurdwara`, `Dukh Niwaran`,
  `Karbala`, `Radio Maria`, also the names of worldwide networks such as `EWTN`
  and `Daystar`. A word that is a team's or a show's name does not count:
  `Dallas Christian College vs Schreiner`, `Judge Faith`, `TBN 24` of Bangladesh.
  Some words, such as `Sahib` or `Mandir`, tell only the faith of a channel that
  is religious for another reason. `Zee Chitra Mandir` shows films.
- **The public register**, for names that say nothing: `KTO`, `SVBC`, `Hidabroot`.
  Its category must be `religious` and nothing else, and so must that of every
  other channel of this name in the country of the list. Among the channels of
  another country, or where the country is not known, the name must be one that
  only religious channels have: `Nour Al Koddass`, but not `Horizon`.

A kind that the channel's own name says (`Good News TV`), that its programmes
show or that a person decided stays. The kind and the faith that discovery wrote
into the Sheet were guesses by the words of that day, so today's words replace
them. A guide that proved to be another channel's says nothing: Argentina's
America TV was religious for `Danbi.Christian.TV.us2`. The step is `complete`,
after the names were cleaned, and `metadataEvidence.facets.genre` is then
`register_religious_channel_of_this_name`.

`config/faith_channels.json` has the faith of the register's channels whose
names don't tell it, each looked up. Without an entry the faith stays empty. Eight
channels that the register calls religious, such as Spain's Trece with its
westerns and DAAI TV of Indonesia, are corrected with their sources in
`config/channel_metadata_facts.json`.

On 28 December 2026 this marked 257 more of 54,356 channels, among them Daystar,
EWTN, 23 with Gurbani and 80 Islamic ones, took the mark off 31, 16 of them
college games, and named the faith of 167 that had none or only
`general_spirituality`. Two fresh Claude agents, one after the other, read 80 of
the changed channels and all 29 others by folder and name only: 104 right, none
wrong, 5 they could not tell. They found DAAI TV and Great American Faith & Living.
India's Ministry of Information and Broadcasting lists the country's devotional
channels, and DreamDTH's guide to them tells their faiths. Of the 100 channels
with a name from either, 95 are marked. Chardikla Time TV, Darshana TV and Good
News TV stay what the register or their own name says.

## A logo by the channel's own name

A channel without a guide has no listing to take a logo from, and its whole
name, `IT - CINE 34 ᴴᴰ`, stands in no public list. Where no other source has a
logo, `scripts/channel_logos.py` takes the list's labels and marks off
([CHANNEL_NAMES.md](CHANNEL_NAMES.md)), asks which country the list means
([CHANNEL_COUNTRIES.md](CHANNEL_COUNTRIES.md)) and looks up, in this order:

1. The guide source's listing of that name in that country, for its logo only.
2. The one channel of that name in that country in the public registry.
3. The one channel there whose name the registry writes a little differently
   (below).
4. For a name that the lists have in at least five countries, the registry's
   channels of that name anywhere. One company must own them in two countries,
   and nobody else more of them, or no second owner may be known. `Animal
   Planet` is such a brand. `UTV` is another company's channel in every country.
   From eight countries on, the American or British logo will do where the
   owners differ, as with `National Geographic`. A logo from the same part of
   the world comes first. A numbered channel, `Fox Sports 2`, must belong to
   a company that has the brand without the number.

Names of general words only, such as `Sport 1`, are never brands. Such a logo
fills a gap: it never replaces the provider's own icon and says nothing about
the guide. `logoProvenance.match` is then `own_name_and_country`,
`name_like_its_own` or `own_name_in_many_countries`.

### Names that the registry writes a little differently

`NearNames` in `scripts/channel_logos.py` knows four differences:

- "TV", "Television", "Channel", "Network" or "The" stands on one side only:
  `Samaa` is Samaa TV. Where both sides have such a word it must be the same
  one, because Islam Channel is not TV Islam. `Channel 24` and `News TV` have
  no name besides it and are left alone.
- A place or an edition behind the name: `9Gem Melbourne`, `ARY News NA`. No
  list of places is needed. A word that stands behind at least four names of a
  country, all known without it, is one.
- A label that belongs to the name. `US Music Choice: Blues` is Music Choice
  Blues and `EX-YU PINK: FILM` is Pink Film, but `PL | Canal+ | TVN` is TVN.
  The lists show the difference: with "Pink" in front most names are known,
  with "Canal+" in front most are known only without it. Behind a label of the
  first kind a name counts only together with it, so `EX-YU PINK: FOLK` does
  not get the logo of Folk TV in North Macedonia. A brand that many countries
  have keeps its logo: `OSN - TLC` is TLC, though OSN's own channels have its
  name.
- An area instead of a country: `EX-YU`, `Carib`, `DSTV`. Its own countries'
  channels come first. Cable services in the Caribbean also carry American
  channels, so `Carib CNBC` gets the logo of CNBC, provided the lists have the
  name among the American channels as well. That keeps out small American
  channels that are called like one of the area.

On 26 December 2026 this found the logo of 1,018 channels that had none. A
fresh Claude agent read 50 logos of this and the next section without knowing
the rules: 47 right, none wrong, 3 unsure. The three are stations that their
list still calls CW, although they have left that network
(`US CW 39 (WSFL-TV) Miami`).

## The logo of a network

`config/brand_logos.csv` holds the logos of networks whose channels say in a
known way that they are theirs, and `scripts/brand_logos.py` the rule. It reads
the whole beginning of a name, never a word somewhere in it: CBS Justice is not
CBS.

`generate_missing_icon_overrides.py` goes by the names in the Sheet. Until the
guide is built an event channel has taken the title of its next game, and a
logo that was chosen for another title is not used, because the channel may be
another one now. So `find_network_logos` in the build asks the rule again with
the names of that day, for channels that have no other logo: places for a game
(`US (ESPN+ 500) | ...`, `Flo 200: ...`, `AU (STAN 100) | ...`) and stations
with their call sign (`US NBC 13 (WHO) Des Moines`). Before this, 499 of the
500 ESPN+ channels of server 3 had no logo, although 496 of them had a game
ahead.

## A logo by the channel's guide

A channel with a guide shows the logo that the guide source names for it. For
some that picture can't be loaded (`RS - PINK KUVAR`), others have none, and
the channel's own name doesn't always tell which one it is (`PT: Panda`). When
nothing else has a logo, `find_listed_logos` in `scripts/build_epg_streaming.py`
takes the public registry's: that of the channel's own name, or else that of
the channel whose guide it shows, `Canal.Panda.pt`, by its exact name in its
country. A guide that is disputed (`identityReview`) says nothing about the
logo.

On 26 December 2026 this gave 468 of the 2,040 channels with a guide and
without a logo theirs. A fresh Claude agent read 40 of them without knowing the
rule: 38 right, none wrong, 2 unsure. The two are the register's present names,
NewTV for Lubelska TV and Nova TV for Nova BH.

## The second logo

Whether a picture can be loaded is known only after the logos are chosen, and
the build takes a guide away when it is another country's, and its logo with
it. `RO: HISTORY CHANNEL` had none, because its listing names a picture that is
gone. So `generate_missing_icon_overrides.py` also notes the public registry's
logo by the channel's own name (the rules above) for every channel that got
another logo or none (`SPARE_LOGO:`), and the build shows it when all others
fail.

Channels that their provider renamed get theirs in the same way. The Sheet's
row is switched off then, and the build starts the channel again under its name
of today, which the provider's own list tells (`--provider-inventory-csv`).

On the three lists of 26 December 2026 this and the addresses below gave 428
channels a logo that had none. A fresh Claude agent read 40 of them without
knowing the rules: 39 right, none wrong, 1 unsure (`AR - PALESTINE NEWS`).

## Logos at Wikimedia Commons

Since 25 August 2025 Wikimedia answers 403 to every request that only names a
library, such as the `okhttp/5.4.0` of the TV app
(<https://phabricator.wikimedia.org/T400119>). The logos of 4,631 channels lay
there on 26 December 2026, those of ESPN+, NBC, CBS and FOX among them. For
2,433 of these the provider names no picture that loads, so viewers of the app
saw letters. The pictures of Wikimedia Commons (4,381 channels, 382 pictures)
are free to copy, so `scripts/commons_logos.py` puts copies on this site, 330
pixels wide, under `logos/commons/`, with a `SOURCES.txt` that links the page
with author and licence of each. The logos of the other 250 channels lie at a
single Wikipedia, are mostly not free, and stay where they are.

- `logoUrl`, `streamLogos` and the XMLTV icons name the copy. `logoProvenance`
  still tells where the logo is from.
- Commons hands out about ten pictures a minute to an agent that gives no
  address, and answers 429 to more. So each build asks for one after the other
  for at most four minutes, those first that most channels show: the first 40
  are the logos of 3,407 channels, and all are there after about ten builds.
  Until then a guide names the address at Commons, as before.
- `.build/logo-cache/commons` keeps the copies between builds. A picture is
  asked for again after a month. One that Commons has no more counts as failed,
  and the channel shows its next logo.
- A copy's name holds a hash of its content, because players keep a picture
  under its address.

A drawing (SVG) that lies elsewhere counts as a logo that can't be loaded: the
app has nothing that draws one, and the channel shows its next logo instead. On
26 December 2026 that was so for 98 channels, `NO: V SPORT 2 HD`, `RO: AXN SPIN`
and `PT - DAZN 2 UHD` among them.

## One address for each logo

`normalize_logo_url` in `scripts/logo_enrichment.py` refuses an address with
parameters, because they can hold a secret. Three hosts add some that name only
a size, a version or the page that linked to the picture. They get one address:

- Gracenote (`tmsimg.com`): the size in which guides ask for a channel's logo,
  `?w=360&h=270`, 7 to 53 kB. The original is 3,200 pixels wide and 90 kB to
  1.2 MB. Until 26 December 2026 the size was cut off here, and 6,813 channels
  had the original.
- Fandom: 330 pixels wide. That also turns a drawing (SVG) into a picture that
  the app can show.
- Wikimedia: without parameters. `thumb.wikimedia.org`, a second address of the
  small pictures, becomes `upload.wikimedia.org`, so that the copies above are
  found for it, too.

Any other parameter, or the same one twice, still refuses the address.

## Guides, files and checks

Exact registry spelling aliases can improve EPGShare matching only when a
single same-country EPG identity exists. Canonical/relaxed collisions,
different editions and competing source IDs block the alias. The existing
current inventory, quarantine, source-catalog corroboration and informative
future-programme gates still apply. The registry never supplies a schedule.

`EPG/server_N_epg.json.gz` keeps the original three-item tuples. Rich source
facts are in the object-row v2 files documented in
[LIVE_PROGRAMME_V2.md](LIVE_PROGRAMME_V2.md), which the build makes for its own
checks and the short summaries. They are not on the website. The SkyTVPlayer
catalog keeps `epg.programme` on v1.

The pre-deployment auditor checks compressed checksums, sizes, server/time
and mapping parity, exact projection of v2 back to v1, logo parity and field
counts. Aggregate production measurements are published at
`reports/live_enrichment.json`. Real programme detail counts exclude
synthetic guides. Synthetic coverage is never counted as a real schedule.

Public registry documentation: <https://github.com/iptv-org/api>.
The registry cache records source URLs, fetch time and SHA-256 checksums.
