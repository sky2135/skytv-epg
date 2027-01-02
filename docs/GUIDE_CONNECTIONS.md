# Which guide a channel gets by its name

`scripts/provider_list_profile.py` learns what the codes and categories of a
provider's list mean, and connects a channel with the guide of the same whole
name in its own country. This page holds what goes beyond that. All of it
applies to every list; a provider's private code never stands in a table.

## Names the guide source writes differently

| Case | Example | Where |
| --- | --- | --- |
| Canada's stations stand under their call sign | `CA CTV Ottawa` and `CA CTV Ottawa Ontario` are `CJOH-DT.ca2` | `scripts/station_names.py` |
| A station of Canada or Mexico stands only in the list of American stations | `CA CHEK TV` is `CHEK-DT.us_locals1`, `Imagen TV` is `XHCTNL-TDT.us_locals1` | `scripts/station_names.py` |
| The name states the station's call sign | `CA TVA Hull (CHOT)`, `44 XHIJ TV Juarez` | `scripts/guide_repair.py` |
| A channel has an everyday name | `CA TLN` is `Telelatino.Network.ca2`, `F3 HNORMANDIE` is `France.3.-.Haute-Normandie.fr` | `scripts/station_names.py` |
| Australia's free channels exist only per city | `AU 7 MATE` is `7mateSydney.au`; `9 Life` and `9 Rush` differ by city and need one | `scripts/station_names.py` |
| A channel was renamed, or its listing has another name | `10 Shake` is `NickelodeonSydney.au`, `TBD` is `ROAR.TV.us2`, `Polsat Sport 2` is `Polsat.Sport.Extra.HD.pl` | `scripts/station_names.py` |
| A network is listed once, its stations differ only in the local news | `ITV Granada` is `ITV1.HD.uk`, `WDR Köln` is `WDR.de` | `scripts/station_names.py` |
| The listing has a name that lists hardly use | `REDZONE` is `NFL.RedZone.HD.us2`, `NHK G` is `NHK総合1.jp`, `ENCORE ACTION` is `Starz.Encore.Action.HD.us2` | [`scripts/everyday_names.py`](#everyday-names) |
| The source writes the country's code in front, or a neighbour's behind | `BABY TV` in Indonesia is `ID.-.BabyTV.id`, `DUO DRAMA` in Estonia is `Duo.Drama.EE.ru` | `scripts/edition_names.py` |
| It says the language of the titles | `HBO` in Hong Kong is `HBO.English.hk`, and `HBO.CJK.hk` behind it | `scripts/edition_names.py` |
| The plain name means the edition for that part of the world | `CNBC` in South Africa is `CNBC.Africa.za`, when it has no other one | `scripts/edition_names.py` |
| The list writes the country behind the name | `MNET JAPAN` is `Mnet.HD.jp`, `TV3 GHANA` is `TV3.gh`. `CNN PHILIPPINES` is a channel of its own | `without_land` in `scripts/provider_list_profile.py` |
| The short form stands in brackets | `CMT` is `Country.Music.Television.(CMT).ca2` | learned |
| One side writes the letters, the other the words, or both | `US OWN - Oprah Winfrey Network` is `Oprah.Winfrey.Network.HD.us2`, `SNY` is `SNY.SportsNet.New.York.HD.us2`, `APTN` is `Aboriginal.Peoples.Television.Network.HD.ca2` | `scripts/initials.py` |
| A family of regional channels says more about the place | `SPECTRUM NEWS 1 ALBANY` is `Spectrum.News.-.Albany.Capital.Region.STVA.us2` | `longer` in `scripts/provider_list_profile.py` |
| A word stands there in the country's own language, or for a part of the world | `TRING HISTORI` is `Tring.History.al`, `AXN ADRIA` in Serbia is `AXN.rs` | `scripts/other_words.py` |
| Two countries write the same name in two ways | `MA - AL OULA` is Morocco's `Al.Aoula.ae`, `EG - AL OULA` Egypt's `Al.Oula.ae` | `_MOROCCO` in `scripts/provider_list_profile.py` |
| A word has several spellings in India | `DD ODIYA` is `DD.ODIA.in`, `CNBC BAZAR` is `CNBC.Bajar.in` | `scripts/other_words.py` |
| India's second feed writes the day behind the name | `Zee Classic` is `Zee.Classic.Tv.Channel.Today.in2`, when the first feed has no programmes | `_OF_TODAY` in `scripts/provider_list_profile.py` |
| The last word only says what the channel shows | `Pogo Kids` is `POGO.in`, when the register calls Pogo a children's channel and nobody has the longer name | `_SAYS_THE_KIND` in `scripts/provider_list_profile.py` |
| A feed writes something around its names | `TRUESPORT 1` is `EN.-.TRUESPORT.1.th`, `SYFY HD` is `São.Paulo/SP..Syfy.HD.³.br`, `SPOTV PRIME 2` is `SPOTV.Prime2(유료).kr` | `without_feed_marks` and `_FEED_MARKS` in `scripts/provider_list_profile.py` |
| The network has one listing for all languages | `NAT GEO TAMIL` is `NATIONAL.GEOGRAPHIC.in`. `Zee News Tamil` isn't Zee News, which has listings in other languages, and `PUNJAB STAR` isn't Star, with which many names begin | `_its_only_listing` in `scripts/provider_list_profile.py` |
| The words are parted in another way | `Z TELE` is Ztélé, which the guide calls `Z.ca2`. At least five letters, and only one channel may have them | `TodaysNames` in `scripts/provider_list_profile.py` |
| No rule can know it | `OTE Cinema 2` is `Magenta.Cinema.2.HD.gr`, `SuperSport Football` is `SS.Football.za` | [`config/channel_names.csv`](#names-that-are-written-down) |
| A word stands before nearly every name | `Punjabi` is `ATN.Punjabi.ca`, `HISTORIA` is `Canal.HISTORIA.es` | learned |
| A station is listed by its number and its country | `TELETICA` and `CANAL 7` in Costa Rica are `Canal.7.de.Costa.Rica.(Teletica).cr` | `_behind_its_number` in `scripts/provider_list_profile.py` |
| One side leaves out "canal" or an article | `CANAL RCN` is `RCN.co`, `TRECE` is `El.Trece.py`; in countries with a Romance language, when nothing else fits | `_ROMANCE` there |
| The list or the guide has the name in the channel's own script | `BS ASAHI` is `ＢＳ朝日１.jp`, `إم بي سي 3` is `MBC.3.ae` | [see below](#names-in-a-channels-own-script) |
| The names are written in Chinese, Japanese or Korean letters | `HUNAN TV` is `湖南卫视.cn`, `TVBS NEWS` is `TVBS新聞台.tw` | [see below](#names-in-chinese-japanese-and-korean-letters) |
| The guide writes Cyrillic letters, the list Latin ones | `MK: NASHA TV` is `Наша.ТВ.mk` | [see below](#names-in-cyrillic-letters) |
| The first of several has no number | `Super Écran 1` is `Super.Écran.ca2`, beside `Super.Écran.2` | learned |
| A note says for whom a feed is made | `BBC News` is `BBC.News.(North.America).ca2` in Canada | learned |
| A whole area is listed under one of its countries | `Carib ESPN` is `ESPN.Caribbean.jm` | `_AREA_WORDS` in `scripts/provider_list_profile.py` |
| Channels of India and Pakistan have an edition for Europe | `IN - COLORS EU` is `COLORS.HD.uk`, `PAK - HUM EU` is `HUM.EUROPE.uk` | [see below](#indian-and-pakistani-channels-for-europe) |
| India's channels have an edition for America | `US (IN) Vijay TV` is `ATN.Vijay.TV.ca` | [see below](#a-channel-sold-in-another-country) |
| The list of a whole area holds channels of the United States | `LAT - STARZ ENCORE` is `Starz.Encore.HD.us2`, `CAR - BET HER` is `BET.Her.us2` | [see below](#american-channels-in-the-lists-of-latin-america-and-the-caribbean) |
| The country stands in the name | `CNN` in Turkey is `CNN.Türk.tr` | learned, for the brands in `worldwide_channels.py` |
| The listing names the maker last | `M+ COMEDIA` is `Comedia.por.M+.es` | `_maker_first` in `scripts/provider_list_profile.py` |

Three listings carry another channel than their name says, and are only used for
the channel they carry: `ICI.Tele.ca2` is Montréal's ICI Télévision, not
Radio-Canada's ICI Télé, `CNN.International.ae` shows France 24, and `HUM.Masala.uk`
has the programmes of Hum News, which took over the place of Hum Masala in
Britain on 7 January 2026.

`CA Addik TV (FR)` is a Canadian channel in French. A note behind a name that
says which language is spoken there doesn't move the channel to another country.

`AR` is Arab in one list and Argentina in another, `SW` Sweden or Switzerland. The
channels behind the code decide: one of the two countries must list at least three of
them, and four times as many as the other. Otherwise the code says nothing.

## Names of yesterday

Lists keep a channel's old name for years, and guide sources don't. `EPIX` is
MGM+ today, Canada's `OLN` is Bravo, Romania's `PRO X` is Pro Arena. Others are
listed under the long form of the name in use: `BTN` is the Big Ten Network. And
the source has old and short names of its own: `STAR VIJAY` is `VIJAY.TV.in`
there, `UNITE8 SPORTS 1` is `ZEE.CAFE.in`, and what it used to call
`Sony.Entertainment.Television.in` is `SET.HD.in` today. The public register of
channels, which the build loads for countries and genres, knows them all: the
further names of a channel, and which channel took the place of a closed one.
`scripts/register_names.py` reads them. They come last, when a channel finds no
guide under its own name nor under the ID of its present one, or only another
country's: Australia's `SKY NEWS` is News24 there, and got Britain's guide. And
they count only where the channel is told beyond doubt:

* within one country. A row that names no country needs a name that no other
  country has (`SONY SIX`, but not `TEN SPORTS`, which Pakistan has too).
* not when the name is another living channel's own in that country, leads to
  two of them, or to one that closed for good.
* not when several channels were joined into one, because their streams may show
  anything now.
* not when a children's channel made room for another kind. Spain's Canal Panda
  became Enfamilia, and that a channel for old series.
* not the edition for abroad, when the row doesn't say that it is one:
  `Шансон.ТВ.International` has other hours than Russia's Shanson TV.

A further name also counts without the country at its end, as lists write it:
`TNT` for TNT Romania, which is Warner TV today. `UK History` isn't History.

Arab countries share one feed, so the names of channels of Egypt, Morocco and the others
count for that feed too: `CAIRO BROADCASTING` would be `CBC.ae`. Until 2 January 2027
only those of the Emirates did. A row's own country comes first, because two of them can
use one name: `النهار` is Egypt's Al Nahar and Algeria's Ennahar. A row that says only
"Arabic" gets neither.

## Names in a channel's own script

The register has only Latin names. Guides and lists also write a channel in its own
letters, and no rule can tell that BS Asahi is `ＢＳ朝日１.jp`, or `إم بي سي 3` the
channel `MBC.3.ae`. But the register says which channel stands behind the names of some
300 guide sites. `config/native_names.csv` has those that are in another script, 936 names
of 880 channels, and `scripts/native_names.py` adds them to the register's further names.
So they lead to the guide in both directions, under the conditions above, and give a
channel its genre too.

Left out are

- the name of a feed for another region, because a site may list Al Jazeera English
  under the Arabic channel, and that of a channel that has closed,
- 12 names that the register has under the wrong channel (`_ANOTHER_CHANNEL`). All of
  them were read on 2 January 2027: Bulgaria's `Канал 4` isn't Nova News,
- the sites' Latin names. They are often a neighbour's (`DUST` for "Alien Nation by DUST")
  and gave wrong guides in a trial.

An Arabic name of general words only, such as `الأولى` ("the first") or `الرياضية`
("sports"), counts just for rows of the channel's own country. The words for "channel" and
"television" in front of a name are no part of it (`قناة ليبيا` is Libya TV), and digits
of other scripts are read as ours (`القاهرة والناس ٢`).

A listing that [is written down](#names-that-are-written-down) for one name of a channel
counts for all its names: `الأولى الكويتية` is the register's `KTV 1`, and that stands in
the table as `Kuwait TV 1`. A name that only says "international" on one side is another
edition and brings nothing.

To renew the table, download the register's `channels.json`, `feeds.json` and
`guides.json` into a folder and run `python3 scripts/native_names.py <folder>`.

## Names that are written down

`config/channel_names.csv` holds what neither a rule nor the register knows: a
country, a name as lists write it, and the name its guide has. A `*` stands for
the rest of a name, so `SuperSport *` and `SS *` cover a whole family. The table is
read after everything the register says, and with the same conditions. A row
belongs in it only when the channel really is the same one, which the
programmes of both or the broadcaster's own announcement prove. A name that some
list made up, or a provider's private code, doesn't.

A name of the table that no other country has (`Saudia SBC`) is believed even where
the row names a whole area. One that ends with `East` is only for a row that says so:
Canada's `ABC EAST` is Boston's station, plain `ABC` can be Buffalo's.

Where two countries use a name for two channels, both stand in the table, even if
only one of them is listed: then a row without a country gets neither. `Sport Klub 5`
is Croatia's `SK 5 HR` or a Serbian channel that nobody lists.

## Everyday names

`scripts/everyday_names.py` holds the names that lists use for 498 listings of 31
countries, where the listing's own name says something else: Russia's `5 KANAL` is
`Пятый.канал.ru`, and Norway's `MAX` is called REX since March 2024. They were found by
writing down the main channels of these countries as lists write them, and looking up
each one that found no listing. It is a table of public facts, and no list's code is in
it. A name counts only in its country and behind a channel whose own name it is.

## A row that names no country

Folders such as `FOOTBALL`, `KIDS` or `4K UHD` hold channels of many countries.
Often the channel's own name tells where it is at home
(`scripts/home_country.py`):

* only one country has the name, in the guide source and in the public register:
  `Super Hungama` is India's. A smaller country's feed repeats its neighbour's
  channels, which doesn't count: `Now 80s` stands in Belgium's, too. A channel
  that the streaming services have must be in the register: `Qello Concerts` is
  listed for Spain only, but has other hours in India and America.
* several countries have it, but most of the folder's known channels are of one
  of them: `TNT SPORT 2` among British channels isn't Brazil's or Chile's.
* several countries list it with the same programmes (see [below](#a-channel-of-a-whole-area)).
* it is [written down](#names-that-are-written-down) for one country only: `SHAHID AFLAM`
  in `SHAHED BOX`.

It needs a real name: `Golf TV` and `4K 1` are none, and in a folder `24/7 CineMania`
it is a show that the provider repeats, not the channel that is called like it. A label that isn't about what
is shown could be a country that nobody knows, and then the row gets nothing:
`NPL | Mega TV` is Nepal's. Neither does a channel for adults, because its name is
often an ordinary word. A network's 4K channel had its own programmes, so an old
name doesn't lead it to the network's channel of today: `4K | ASTRO SUPERSPORT UHD`
isn't Astro Premier League.

On a public playlist of 11,211 channels that names no country the engine found
351 guides before this, and about 1,720 with it, 97 in 100 of the right country.
[A list that never names a country](ANY_PLAYLIST.md#a-list-that-never-names-a-country)
can also tell it by its guide IDs, or as a whole.

## Marks that are no part of the name

* Small raised letters: `NOVA SPORTS 5 ᴿᴬᵂ ᴱᴼᴺ`, `KANAL Dᴴᴰ`.
* A picture height behind the channel's number: `BEIN SPORTS 4 480`.
* A plus behind 4K or UHD: `NESN UHD/4K+` isn't NESN+. Only one behind HD can belong
  to a name, as in `Nick HD+`.
* The codec: `Sky Krimi -HD (Local) ''hevc h.265''`.
* A word the list puts behind many channels, as in `Das Erste -HD (Local)
  Magneta`. It is learned for each label in front of the names: without the word
  they must be known channels, at least eight of them, and with it hardly one
  is. `FL` behind `CA` says nothing, behind `US` it is Florida. Areas, languages
  and countries stay, because `COLORS EU` and `Nickelodeon Português` are other
  editions.
* A word the list puts in front of many channels, as in `US Latin ESPN Deportes` or
  `US Asian (Hindi) Aaj Tak`. It is learned the same way, for each label: a third
  of the names must be known channels without the word, and hardly one with it.
  `SuperSport` isn't such a word, although some country has a channel `Blitz`.
* A kind of channel in front (`Religious 3ABN Latino`), or a mark between the
  country and the name (`IN-NEWS | India TV`, `D2H | AAJ TAK`).
* Letters in brackets that only repeat the name: `NBA (ATL) Atlanta Hawks`.
* Lost letters: `TVN Fabu?a` is TVN Fabuła, when only one word of the country's
  guide has letters in place of the lost ones.
* The country's own name, in front or behind: `Sat 1 Austria` is `SAT.1.at`, `ARGENTINA
  PAKAPAKA` is `Pakapaka.ar`. In Portugal and the Arab countries the language says as
  little (`Nickelodeon Português [PT]`). It counts where the rest is a channel for the
  whole world: `CNN PHILIPPINES` and `BBC NEWS ARABIC` are others.
* A code in brackets that only the channels explain. One list writes `DSTV: SABC 1 FHD
  [AZ]` for South Africa. It is learned like a label in front, and a row that names its
  country already doesn't need it.
* A service in brackets that no listing has: `US (RK) Grit Xtra`, `Carib Rush Sports (APP)`.
  These are two capital letters that are no state of America, or the name of a service. The
  whole name is tried first.
* A country behind a channel of a whole area: `EX-YU: EUROSPORT 1 | RS` is
  Serbia's Eurosport.

* The TV company that sells the channels: `(AR) Claro AXN HD`, `Is: Yes Discovery
  Channel`. It is learned for each category in which nearly every name begins with
  the same word: without it many of the names must be known channels, and with it
  hardly one is. `beIN` in `beIN SPORTS 1` is part of the name, and so is a free
  service (`Pluto TV Movies`), whose channels are its own. The app keeps showing
  the company, only the guide is looked for without it.

## Nearly the same name

These come last, when the whole name leads nowhere, and only where the row itself
names its country.

* The same words in another order: `TR - HISTORY VIASAT`, `ARENA 1 PREMIUM`. One
  word must be a name of its own; `TV9 NEWS` isn't `News.9`.
* One typing mistake: `STAR PARVAH`, `Comedy Cetral`, `AL JAZERA`. The mistake
  stands inside a word of at least six letters that no guide in the whole source
  has, and every other word and number is the same. A name of one word needs seven
  letters: `SAMRRA TV` isn't Samira TV, and Karnataka's `JANATA TV` not Haryana's
  Janta TV. Beside another word, five letters are enough when they are all there
  and only change places: `Super Ercan 2` is Super Écran 2.
* One word is written as its first letter: `COLORS R` is `ATN.Colors.Rishtey.ca`.
  Only one of the country's listings may fit, and a real name must stand beside the
  letter: `D SPORTS` isn't `DD.Sports`. N, E, S and W can be a direction, as in
  `BBC ONE EAST W`.

## A channel of a whole area

`LAT - FORO TV` or `VIP - NICKELODEON` in `DSTV AFRIQUE` don't say which country's
channel it is, and several countries' listings have the name. When at least two of
them have programmes now, and all of those show the same, the first is used. The
same means that nine programmes of ten start together, most of them under one title,
or that four of five start together under one title: Serbia's and Bosnia's listings
for Pink Movies differ in a film a night. They often show something else: Space and
Golden have other hours in each country. A name with `EAST` is left out, because
Univision East is America's.

Any listing of a country can confirm the others. EPGShare's Serbian and Bosnian ones
of Pink Kids write the titles in two ways ("Džo Kid", "Joe Kidd"), but the
[second source's](SECOND_GUIDE_SOURCE.md) Bosnian one agrees with the Serbian. The
hours that are over count there as well, because its listings for Jamaica and
Trinidad end every evening.

Where the countries of an area speak several languages, those that share one are
asked by themselves (`_ONE_LANGUAGE` in `scripts/provider_list_profile.py`): Serbia,
Croatia, Bosnia and Montenegro without Slovenia, whose HBO shows something else, and
Jamaica, Barbados and Trinidad without the Dominican Republic, which gets its
channels in Spanish. These three islands get the same channels: 38 of the 45 that
two of them listed on 1 January 2027 showed the same. So `Carib OWN` takes
Trinidad's listing when Jamaica's says nothing. CNN, HLN, TNT and Zee TV differed and
have no guide.

A general word names no channel, `EX-YU: FILM`, but it does behind a brand in the
label: `EX-YU PINK: FILM` is Pink Film.

In Africa one company serves many countries, and a guide lists its neighbours' channels:
Tanzania's Wasafi TV stands in Kenya's. Such a listing is taken when only Africa has the
name and no second country there has a channel of its own called that. Kenya and Uganda
have an NTV each, so Uganda's gets nothing from Kenya. Canal+ sells one offer to all
of French-speaking Africa. Its guides for the Ivory Coast and Senegal serve `C+ AFRIQUE`,
Mali, Cameroon and the others.

A country of an area may have a channel that nobody lists, and another country one of the
same name: `Carib LOVE TV` is Jamaica's and not America's LOVE. The public register tells
that, and the row stays empty.

## Stations of a network

`scripts/station_names.py` names the networks and their regions. A station with
hours of programmes of its own is left out (Record's in Brazil, Multimedios'
Canal 6 in all cities but Mexico City, whose edition is the only one listed), and so
is a place whose clock differs from the network's, unless the source has the feed it gets:
Tijuana gets Azteca Uno's feed "-2 Horas", and Canal Once from its own station
(`XHTJB`), an hour after Mexico City. Ciudad Juárez, Nogales, Cancún, Hermosillo
and Chihuahua get none. The source lists some of their stations at Mexico City's
hours, but it does the same for Azteca 7 in Tijuana, which comes two hours later.
Chihuahua has had Mexico City's clock since October 2022, but two stations of Azteca
Uno, one an hour after the other, and nothing says which one a list means.

A list that puts its city behind every channel (`Golden (Tijuana)`) is read without
it, but not for a network of this table: `Las Estrellas (Tijuana)` takes the feed
"-2 Horas". Azteca 7 and Nu9ve get none there, because nobody lists their later feed.

## Letters of another table

Letters that were read with the wrong table on the way (`TÃ©lÃ©`) are put right
before a name is read, and so are words drawn with letters of another alphabet
(`ƧKЧ ƧPӨЯT` is Sky Sport). A word that is Russian stays Russian, also when some of
its letters were typed in Latin.

## Names in Cyrillic letters

Russia, Belarus and Ukraine stand together in EPGShare's list for Ukraine, most
of them in Cyrillic letters. The end of an ID says whose channel it is:

| End | Whose | Example |
| --- | --- | --- |
| `.[RU].ua` | Russia's | `Дом.кино.[RU].ua` |
| `.[CIS].ua` | a neighbour's of Russia, mostly Belarus's | `Беларусь.1.[CIS].ua` |
| `.[EU].ua` | from elsewhere, for all of them; with a country behind the name it is made for that one | `viju.History.[EU].ua`, `TiJi.Россия.[EU].ua` |
| `.ua` | Ukraine's | `Новий.канал.ua` |
| `.[UA-RU].ua` | Ukraine's with Russian titles, used where the other one is missing | |

Provider lists write these names in Latin letters, each in its own way:
`PERVIY KANAL`, `KINOSERIJA`, `HTB` for НТВ. `scripts/cyrillic_names.py` reduces
both sides to how they sound. Two names are the same channel when

* they sound alike and no other channel of that country does,
* they differ by one letter and have at least nine (`PYATIT KANAL`), never by a
  number, or
* the list uses the channel's former or second name: TV1000, ViP and Viasat are
  called viju in Russia since March 2023. The table is in the same file.

A channel from elsewhere (`[EU]`) is only taken when no other country has the
name. `Animal Planet` in Russia is another edition than Britain's.

A genre in front of a name, `RU: Kids,Мульт HD`, is no part of it. It is learned:
at least three known channels must stand behind the word.

North Macedonia's listings are all in Cyrillic letters, and a part of Bulgaria's and
Serbia's. There each letter has one sound, so the names are simply written in Latin
letters as well, without marks and as English does: `Наша ТВ` is `NASA TV` and
`NASHA TV`. The second source adds `Cyrillic` to some, which is no part of the name.
`BNT 3` and `BNT 4` are the names that BNT HD and BNT World have since 2018, and
EPGShare still uses the old ones.

Ukraine gets many channels in an edition for several countries, which its file names:
`Discovery.Восточная.Европа.[EU].ua`. Where it lists no channel of the plain name,
that one is meant. One with `(-2)` is for viewers two hours further east and isn't used.

The second source has files for Belarus, Kazakhstan and Kyrgyzstan, so these are
countries of their own, and `[CIS]` comes after their own listings.

## Names in Hebrew letters

Israel's list names most channels in Hebrew, provider lists write `KESHET 12`, `YAM
TICHONI` or `HIDABROOT`. Hebrew leaves out most vowels, so `scripts/hebrew_names.py`
turns each letter into the Latin letters that lists use for it, with any vowels in
between. Besides:

* words that say what a channel shows are translated (`TURKISH DRAMA 2`, `HOME
  PLUS`), and "channel" and the note "live broadcast" are no part of a name;
* the public channels are known by their number as well: `CHANNEL 12` is Keshet. A
  number needs the word "channel", because `YES 3` is a film channel;
* several channels are listed twice. The listing without the note "live broadcast"
  is taken, its times are to the minute;
* one name must lead to one channel. `YALDUT` and `Yalduti` are two.

## Names in Chinese, Japanese and Korean letters

Half of the listings of China, Taiwan, Hong Kong, Japan and Korea are written in
their own letters, and lists write them in several ways. `scripts/east_asian_names.py`
knows, for each listing,

* the half in the other script: `TLC.旅遊生活頻道.tw` is `TLC` and `旅遊生活頻道`, but only
  if one channel of the country has that half;
* the name without the word for "channel" or with it: `年代新聞` and `年代新聞台`;
* the letters of the mainland and of Taiwan: `东森新闻台` is `東森新聞台`;
* a word like "news" or "sports" in English and in their letters: `SBS 스포츠`;
* China's provinces: `HUNAN TV` is `湖南卫视`.

`高清` and `고화질` mean HD. Two letters make a whole name there, `民視`. A plain `CCTV`
names none of its channels.

## Names in Greek letters

Greece's list writes many channels in Greek. Provider lists use their sound
(`VERGINA TV` for `Βεργίνα.TV`, `VOULI` for `ΒΟΥΛΗ`) or their look (`EPT 1` for
`ΕΡΤ1`), and `scripts/greek_names.py` gives both. The channel's own Latin spelling
goes first where the source has one.

## Channels that are the same everywhere

Euronews, CGTN, NHK World or BBC News show the same programmes at the same
moment in every country. `scripts/worldwide_channels.py` lists them. When a
channel's own country has no listing of them, another country's is used, those
with English titles first.

The table was measured: on 25 December 2026 the listings with one name in at
least three countries were compared over 36 hours, and nearly all of them agree.
CNBC, Fashion TV, Love Nature or Baby TV don't, and are left out. Some brands
have an edition of their own in a few countries. There the plain name means
that edition: `CNN` in Turkey, `Euronews` in Albania, `Sky News` in Australia.

South-East Asia, Hong Kong and Taiwan share the feeds of 37 more channels, AXN,
HISTORY and Animal Planet among them. On 1 and 2 January 2027 at least three of these
countries listed each of them, and all of them the same titles at the same minute. So
`TH: AXN` takes Singapore's listing when Thailand's is empty. Each channel has the
countries where that is true: Taiwan's Cartoon Network and Indonesia's TLC show
something else. HBO, Cinemax and Warner TV aren't in the table, because they differ.
Vietnam's listings have many channels of both tables at a wrong hour: Discovery an hour
late, ABC Australia two and a quarter, DW seven. So they are left out, and its viewers
get another country's.

On 2 January 2027 the names that the three lists use where no listing of the country
has them were looked up in all other countries and in both sources. Where several list
one, their programmes were compared again. TSC, Travelxp, Hungama, Zee News and Peace TV
have two feeds and are left out, or only count outside the countries of the other one.
About 150 more have a listing in one or two countries only, which proves nothing. They
stand in a table of their own (`_WITH_ONE_FEED`), looked up one by one, because there is
just one such channel: a country's channel for its people abroad (`RTS SAT`, `CANAL
ALGERIE`), or a small one with one signal (`AREWA 24`). A name there must mean that
channel in whatever country it stands.

## Free streaming channels

Many American channels in a provider's list come from Plex, Tubi, Peacock or
DistroTV: `US Real Crime`, `US (TB) Lone Star`. The guide source files them
under the service that shows them, `plex.tv.Real.Crime.plex`, and not under a
country. Such a listing is used for the channel of that whole name in the United
States when America's own lists don't have it.

This was measured, too: on 25 December 2026 nearly all channels that stand both
in Plex's list and in Peacock's or America's showed the same programmes at the
same minute. The same names in Britain's Rakuten list did so in only half the
cases, so a channel of another country takes none of them.

Two Arab services stand in the lists of the Emirates and of Saudi Arabia, with the
language of their titles in front: `en:.LBC.Sat.ae`, `EN:.Asharq.sa`. They are used
the same way for Arab channels, English titles first. Their hours are right: 25
channels show what independent listings have at the same minute. A name of general
words takes none of them (`EN:.Movies.Action.sa` is Shahid's own), nor does a brand
with an Arab edition (`en:.Sky.News.ae` is Britain's Sky News).

Rakuten's channels for eleven countries stand in Belgium's list, `UK:.GB.News.be`.
They are not used. On 25 December 2026 more than half of those that could be
compared stood exactly two hours early (GB News, POP, Gambero Rosso), the others
were right, and nothing in the list tells which is which. They tell one thing: a
country with an edition of its own doesn't get another country's. `Vevo Pop` in
`UK | Music` stays without a guide. A row with Rakuten's name is one of these streams:
`US Real Wild (Rakuten)` had none of the 85 programmes of Plex's Real Wild on 2 January
2027. It only gets the guide of a channel that is the same everywhere.

Many of these channels are named with their network, and one side leaves it out:
`Modern Marvels by History`, `Torque Presented by History`, `Deal or No Deal: Powered by
Banijay`. `scripts/network_names.py` lets such a listing answer to its name alone, and a
row without a listing ask for it, unless two networks have a channel of that name or it
only names a kind (`Horror by ALTER`). `Touched by an Angel` is a whole name.

The words in front of a name count here. `US Music Choice: Smooth Jazz` is a
channel of Music Choice, and `24/7: Dr Phil` the provider's own loop. Neither is
Plex's channel of that name. A note in brackets, `(TB)`, only tells the service.

## An empty listing

The source often has a channel twice, and only one of the listings has programmes:
`CTV.LIFE.HD.ca` is empty, `CTV.LIFE.CHANNEL.ca2` isn't. When all listings of a
channel's name are empty, the list is read once more without them
(`behind_empty_ones`). Only the same name in another spelling counts then, because
nothing else proves the find:

* it may leave out "TV", "channel" or "network", but not have one of them for another:
  the Weather Channel isn't the Weather Network;
* it may have one other vowel: `MBC MASER` is `MBC.Masr.ae`;
* it may not be written shorter: Zee Cinema isn't `ZEE.CINEMALU.in`, and Band SP not
  `Band.Sports.br`;
* it may not leave out the country: `Sky Sport 3` isn't Sky Sport Austria 3;
* an "HQ" that the listing has belongs to the name, and a 4K channel that is listed for
  itself has its own programmes: `CBS.Sports.HQ.us`, `Now.Sports.4K.2.hk`. A number
  behind 4K counts the channels in 4K, so `NOW SPORTS 4K 2` never gets Now Sports 2.

Of several listings the whole country's goes first, then the one with titles that more
people can read, then no 4K feed for an ordinary channel, then the same coast. Canada's
Sportsnet West isn't Sportsnet Pacific.

## A guide of another country

An automatic guide from another country is mostly the wrong one: `AL: Cartoon
Network` showed America's programmes, `|AU| SEVEN HD` those of a British
channel. Such a row gets its own country's guide. Without one it shows a
placeholder, because a wrong guide is worse than none. The other country's
guide stays only when

* the row's country is not named by its label or category, only learned,
* it is a neighbour's feed (France's in Belgium) or North America's shared one,
* the channel is in the table above, or
* no other country has a channel of that name (`NL: Zee Cinema`).

## A neighbour's guide

In the right country, too, an automatic guide may be another channel's:
`UK SD : Discovery Turbo` showed Discovery's. It gives way when the channel's
own listing exists and the present guide's name lacks a word of the channel's.

It also gives way when the own listing has the channel's very name, and the
present one says less or more (`_named_exactly`). Whether they really are two
channels, the programmes tell: where both show the same, nothing changes. "4K",
"UHD" and "HQ" have to stand in the channel's name, too.

| Channel | Had the guide | Now |
| --- | --- | --- |
| `CA (Asian) B4U MUSIC` | `B4U.Canada.ca2` | `ATN.B4U.Music.ca` |
| `US CBS Sports HQ` | `CBS.Sports.Network.HD.us2` | `CBS.Sports.HQ.us2` |
| `PL Discovery HD` | `Discovery.HD.(niem.).pl`, the German edition | `Discovery.Channel.HD.pl` |
| `FI: MTV HD [SUB FI]` | `MTV.Sub.fi` | `MTV.fi` |

A guide of another country that only the language in the name let in gives way
to the one of the label's own country: `MY Colors Tamil` has a listing in
Malaysia, `UK-Colors Gujarati` one in Britain.

A listing of one town's station is nobody else's: `МТВ (Волгоград)` isn't
Russia's MTV, and `7 канал (Нефтеюганск)` not every channel 7. Only a name that
no other channel has is found without its town: `RU: Союз HD` has
`Союз (Екатеринбург)`.

India's networks have a channel for each language, and a list that sorts its
channels by language leaves it out of the name. `IN-KN | Colors FHD` in `INR |
Kannada` is Colors Kannada, not the Hindi channel. So the language that a
channel's label or category names counts as part of its name wherever the source
has such a listing. Nick or Discovery are one channel in all languages; that
shows in the programmes, which start at the same minute in both listings, and
then the present guide stays.

A channel can also say its language itself, and then a guide without that
language is only right for a network with one channel for all of them
(`scripts/named_language.py`):

| Channel | Had the guide of | Now |
| --- | --- | --- |
| `BD: Republic Bangla` | Republic TV, in English | its own, `R.Bangla.in` |
| `MARATHI: SHEMAROO MARATHI` | Shemaroo TV, in Hindi | its own, `Shemaroo.Marathibana.in` |
| `IN-TM \| Zee News Tamil` | Zee News, in Hindi | none: Zee's news channels in other languages show other programmes |
| `IN \| Discovery Kids Hindi` | Discovery Kids | the same: the Tamil listing shows the same programmes |
| `PB: Vision Punjab` | Channel Vision | none: apart from the language the names differ, too |

English is left out, because a network's channel without a language in its name
is often the English one.

Bangladesh's stations stand among the Bengali channels of India, and no guide
source lists them. Several have a namesake in India: NTV is a Telugu channel
there, ETV too, News 24 a Hindi one. The module knows the names of
Bangladesh's stations, and in a folder of Bengali channels they take no Indian
guide that isn't Bengali.

Two more connections prove nothing and are taken off:

* only a number in common, while the name says what the channel shows:
  `CZ - SPORT 1` on `1TV.cz`, Russia's First Channel;
* for a row whose country isn't known, only a number or a word that is a channel
  in several countries, behind a word that nobody can read: `CRI: Star 4K` on
  Canada's Star.

## Radio stations

A row with the label `radio` gets nothing. Some lists don't say it: server 2 has 130
rows like `.UK = BBC 2` and `.IRE = Nova FM` without a folder, and until 2 January 2027
BBC 1 to 4 had the television channels' programmes. So a group of rows with the same
folder and the same signs around their code counts as radio when it has 20 rows or more,
two in five of them say "radio" or "FM", and none says "TV" or names a picture quality.
Such a row takes a listing with `Radio`, `R2` or `2FM` in its name (`BBC.R2.uk`,
`RTÉ.2FM.uk`), a plain one only if the name has no number (`Heart.uk`), and never one in HD.

## American channels in the lists of Latin America and the Caribbean

Folders for all of Latin America or the Caribbean also hold channels that only the
United States have: Starz Encore, MSNBC, Telemundo Miami. On 25 December 2026 nine
of them could be compared with a listing made for the islands. AWE, Cooking
Channel, Daystar, Fox Sports 2, Lifetime Real Women, MTV, TLC and World Fishing had
the same programmes to the minute, truTV 39 of 45. ESPN, ESPN2, HBO Family, History
and AMC had others: those have an edition of their own there.

So such a row gets the American guide where no other country's list has a channel
of its name (Canada's may), and where the name says enough: `COMEDY TV` doesn't. A
coast says it too, for the Spanish networks: `LAT - TELEMUNDO EAST` is America's,
`LAT - TELEMUNDO` Latin America's. A row that also names one country, as in `LAT -
MXC| CINEMA DINAMITA`, stays that country's.

An American station is known by its network, number and city in those folders too:
`(MX) ABC Channel 9 Tucson (Nogales)`, `Carib MY 33 (WBFS) Miami`.

## Indian and Pakistani channels for Europe

Broadcasters of India and Pakistan send one edition to Britain and the rest of
Europe, at other hours than at home. Lists put `EU`, `EUROPE` or `UK` behind such a
name, and Britain's feed has the listing. On 26 December 2026 six of these channels
had a guide of their own to compare with. Every programme of it stood in Britain's
listing at the same minute: Zee TV (48), Colors Rishtey (59), Sony SAB (73), B4U Music
(64), Star Plus (69) and Star Bharat (54), the last two under the names Utsav Plus and
Utsav Bharat.

So a row of India, Pakistan, Bangladesh, Sri Lanka or Nepal that ends this way gets
Britain's listing of the name. Britain may give a short or general name to a channel
of its own, so `KTV EU` and `TV ONE EU` get nothing: its KTV is Kent's, and its TV
One isn't Pakistan's. Neither does a name that more than twelve countries have, such
as Discovery.

Another edition goes to North America: `PAK - ARY DIGITAL (NA)`, `GEO TV USA`. Those get
America's listing, or else Canada's.

## A channel sold in another country

Some lists put a mark behind the country code that tells who sells the channel:
`IN (TO) Zee TV` stands in `US | Entertainment`, `FR (C+CAR) TF1` in `AFRICA |
CARIBBEAN`. Such a feed often runs at other hours. France's channels show their
evening several hours later in the Caribbean, M6 a day later in Réunion. So a
row whose code is followed by such a mark, in a category that names another
country, gets no guide by its name. A name with the place in it, `FR (C+CAR)
Trace Caribbean`, leaves no doubt and gets its own. In North America the listing
that America or Canada has of the channel counts: `AR (TO) Al Jadeed` is
`Al.Jadeed.us.openepg`. It must be the whole name: `IN (TO) Just In` isn't
America's court channel Just. And `AR (TO) MTV` is Lebanon's channel, not
America's: a name that more than three other countries have, but not the country in
front, is somebody else's, and so are the names in `_AMERICAN_NAMESAKES`.

India's channels are sold in many countries, and there the row names both:
`US (IN) Vijay TV`, `US Asian (Hindi) Aaj Tak`, `UK-PUNJ | Sangat TV`. America's
and Canada's guides list 65 of them. On 1 January 2027 only 11 of those had
India's hours. The others ran at other times, and most showed other programmes:
America's Star Bharat had `Mahabharat` while India's had `Savdhaan India`. So

* such a row gets the listing of the country in front, and in North America also
  the neighbour's: `ATN.Vijay.TV.ca`, `AAPKA.Colors.US.us2`, `AAJ.TAK.us.openepg`.
  Ten channels that both countries list show the same at the same minute in seven to
  ten of ten programmes, SET Max, SAB and B4U among them. Star Plus, Sony and Zee TV
  don't, so there only the country's own listing counts (`_EDITION_IN_EACH`);
* India's listing is taken off it, even when there is no other;
* the language counts as part of the name: `US Zee (Kannada)` is Zee Kannada
  there too, and not America's Zee TV;
* a name that America gives to a channel of its own says nothing about
  Pakistan's TV One, the Tamil Mega TV or India's MTV (`_AMERICAN_NAMESAKES`).

The channels of China, Taiwan, Hong Kong, Japan and Korea have editions for abroad
too, so `US (CN) Hunan TV` gets no guide from China, and `US (CN) CCTV-4` is
`CCTV4.us` (`_EDITIONS_ABROAD`). Arab and European channels are seen there as they are
at home.

## Titles in other letters

A listing counts as real whatever letters its titles are written in. Many of
India's channels are listed twice, in Latin letters and in their language's own.
When both listings start their programmes at the same minutes, the channel gets
the one in Latin letters.

## What is counted

Guides a reviewer chose are never changed. The build's source provenance counts
the rows under `learnedGuideConnections`: `correctedCountryRows`,
`otherCountryPlaceholderRows`, `ownListingRows` and
`otherChannelPlaceholderRows`. The metadata of each row says which guide was
taken off (`guideWithheld`, `replacedOtherCountryGuide` or
`replacedNeighbourGuide`). No later step gives a row the guide back that was
withheld from it, though the names are alike: "UK: Hum Masala" isn't what the
listing "HUM.Masala.uk" shows.

## Trying a change

Run the benchmark in `scripts/read_provider_list.py`, compare the real lists,
and have changed rows checked without telling the reviewer the rule. `CLAUDE.md`
holds the steps.
