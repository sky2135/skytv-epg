# The guide of any playlist

The engine makes the guides of our own servers. It can also make the guide of a
list that it has never seen, such as one that a viewer brings along.

```
python3 scripts/guide_store.py --source epg_ripper_ALL_SOURCES1.xml.gz \
    --catalog epg_ripper_ALL_SOURCES1.txt --second-guide-dir second-guide --out guides.sqlite3
python3 scripts/playlist_guide.py --list playlist.m3u --store guides.sqlite3 --out guide
```

The first command runs once for each new file of the guide source, and the second
for each list. The result has the same files as our own servers' guides: XMLTV for
TiviMate and JSON for the app. At the end the second command prints how many
channels it found a guide and a country for, and the largest folders without.

## The store

`scripts/guide_store.py` reads all 28,000 listings of EPGShare and does once what
doesn't depend on a list: a listing at a wrong hour is moved, an evening that is
printed twice is taken out, and a listing with another channel's programmes is
emptied. The listings of the [second source](SECOND_GUIDE_SOURCE.md) come along.
The store is the build's own database with one table more, `guide_store`, which
says what it was made from.

A list works on a copy, because a build adds to the listings that it uses. So one
store serves any number of lists at the same time.

`scripts/xmltv_programmes.py` does the reading. It cuts the file where a programme
begins and gives the pieces to several processes.

## The list

`scripts/playlist.py` reads M3U playlists, the answers of an Xtream server
(`get_live_streams`, with `--categories` for `get_live_categories`) or of a Stalker
portal, tables, and the channel files of satellite receivers and media players. It
takes what real lists look like: names with commas and quotes, attributes without
quotes, folders on a line of their own, packed files, and broken lines, which cost
only themselves. `scripts/list_text.py` finds out the encoding. Movies and shows are
left out while reading, so that a file with a million of them takes seconds:
[another command](ANY_PLAYLIST_TITLES.md) makes theirs.

Only a stream's number is taken from its address. The address itself, which can
hold a password, is never kept, and no output or message has it.

`--provider-guide` takes the provider's own XMLTV file. A channel keeps the guide
that its provider gives it, as long as that shows this channel
([whose guide it is](PROVIDER_GUIDE_OWNERS.md)).

Then `scripts/build_epg_streaming.py` does the same steps as for our own lists,
with the learned labels, the repairs and the placeholders. There is one engine to
improve.

## A list that writes its names another way

`scripts/provider_list_profile.py` learns a list's codes and reads a country in front
of a name, or in its folder. Many providers write "BBC One UK", "UNITED KINGDOM BBC
ONE", "BBC_One_UK", "101 BBC OneHD" or "═══ UK ═══" instead. `scripts/list_habits.py`
finds out what a list does to its names and takes it back. That is for reading
only: the guide has the list's own names and folders (`listed_name` and
`listed_category` in the mapping).

1. **Every name by itself** loses what is no part of it: signs that nobody sees,
   "(Backup 2)", "- FHD - 50fps - H265", and the picture's quality that is glued to
   it. Flags become countries, and a text that was read in a wrong encoding becomes
   right ("РџРµСЂРІС‹Р№" is "Первый").
2. **Habits** are learned from the whole list: a number for each channel, the
   provider's address, the same words behind many names, names without spaces
   ("SkySportsNews"). Words only go where the guides know the names without them.
3. **The country** can stand behind a name or in front of it without a sign, in a
   heading above its channels ("##### TURKEY #####"), in `tvg-country`, or in a folder
   such as "TV/UK/Sports" and "Royaume-Uni | Infos". It can be a code of two or three
   letters or the name in one of 50 languages (`config/country_names.csv`). A code is
   a country where that has such a channel, or where most names have one at this
   place: "FOX 31 Denver CO" isn't Colombia's.
4. **A folder can have the rest of the names.** "Seven" in "Sydney" is Seven Sydney,
   "ABC" in "US | New York" New York's ABC, and "Main Event" in "Sky Sports" Sky Sports
   Main Event. That counts where the guides know at least three of a folder's channels
   together with its words, and in a list with several such folders also where they know
   one. A city's folder tells the country as well. What only another city of the list has
   gets no guide here, because Perth is three hours behind Sydney.
5. **What the next steps read by themselves stays as it is.** They learn a code from
   all names that have it, and would learn less if only some of them were changed.
   Where only the name as it was written leads to a guide, it is kept too.
6. **A folder for adults** stays one whatever else is read in it, because the app hides
   its channels. `scripts/adult_folders.py` knows the words of some 30 languages, ages
   ("FSK 18", "-18"), "🔞" and "A D U L T".

A new habit belongs into a rule there, with an example in `tests/test_list_habits.py`.
Each of its layouts has to give every channel the same guide as the plainest one.

The countries' names come from the Unicode Common Locale Data Repository, under the
[Unicode License](../config/country_names.LICENSE.txt). Names that only lists use
("KSA", "Turkiye") were added by hand.

## A list that never names a country

Most lists write a country in front of a channel or in its folder. Others have
"Sky Sports Main Event HD" in "Sports". A name alone is no proof, because several
countries can have a channel of that name. If fewer than half of the channels name
a country, `scripts/unnamed_countries.py` asks what the list as a whole tells:

1. **The guide ID that the list gives the channel**, where that ends with a
   country and names this channel: `DasErste.de@HD`. Of 3,258 such IDs in a
   provider's list 96 % had the country that the list names, and most others a
   neighbour's. If the folder only names a language, the ID decides too, because
   Mexico's channels are in "Spanish". An ID of our own guide sources counts as it does
   there: `CBC.Sofra.ae` is any Arab country's. The channel's own name counts more:
   "Eurosport 1 Portugal" has the ID `Eurosport1.fr`, after the company. What is
   behind an `@` counts more too: `MTV.us@DK` is MTV's Danish edition, and
   `DW.de@Arabic` and `MTV.us@LatAm` are no single country's.
2. **The list's company.** The engine looks up in which countries each name is a
   channel. A list is one country's if that has at least six of ten of the
   names, and two and a half times as many that a rival lacks as the other way
   round. Four names at least must be no other country's. A list with fewer than
   25 known names needs a clearer lead. What the first country lacks can be a
   second one's, up to four. A name that two of them have stays open, unless its
   folder is clearly one's. Both sources' names are asked, and then EPGShare's
   alone, because the second source repeats channels in their neighbours' files.

The country is added to the folder that the engine reads, "Sports | United
Kingdom". The guide for people keeps the list's own folder
(`listed_category` in the mapping).

124 lists were made of one country's channels of our servers, without their labels
and folders. 79 got the right country, and 41 stayed open, mostly with fewer than
25 known names. Ireland's two counted as Britain's, one of Haiti as France's, and
one of Bulgaria got a second country. All channels of a server mixed like that stay
open.

## What was measured

On 1 January 2027, with the guide files of that day, on a computer with four
processors. The store took two minutes.

* **Our three servers' lists** as plain playlists, with nothing but names and
  folders, made at the same time in three to four minutes. The published guides,
  which also have what reviewers chose and the provider's own guides, had a guide
  for 98.2 %, 95.7 % and 95.7 % of their channels here too. 102, 228 and 179 other
  channels had one that the published guide lacked. All three as one list of 53,799
  channels took six minutes and got as many guides.
* **Two public playlists** of 11,209 and 12,500 channels, two and a half minutes
  each. The first names no country: with the steps of the section above 2,832 of its
  channels had a guide, without them 1,719. Most of the others are local stations and
  internet channels that no source lists.
* **The main channels of 44 countries** of Europe and Latin America, 3,177 names as
  lists write them: 2,640 find a listing with programmes, 192 one without any at the
  time. Nearly all of the other 345 are closed or stand in neither source.
* **Those of 33 more countries** in Northern and Eastern Europe, Asia, Oceania, Africa
  and North America, 4,420 names, on 2 January: 3,390 find a listing with programmes, and
  2,967 did with the engine of the day before. Kenya's, Ghana's and Pakistan's own channels
  have hardly any programmes in either source.
* **Ways of writing a list**: `scripts/read_provider_list.py --benchmark` writes the
  same channels the way fourteen providers might. Two of them name no country.

On 2 January 2027 with lists that the engine had never seen:

* **The same 3,520 channels of 110 countries, written in 147 ways.** So many of them had
  a guide without `scripts/list_habits.py` and with it:

  | written as | without | with |
  | --- | ---: | ---: |
  | `UK: BBC One HD` in `UK \| General` | 2,607 | 2,621 |
  | `BBC One UK` | 48 | 2,620 |
  | `BBC.ONE.UK` | 51 | 2,621 |
  | `101 BBC One` in `UK` | 101 | 2,592 |
  | `UNITED KINGDOM BBC ONE` | 176 | 2,626 |
  | `uk-bbc-one` | 90 | 2,576 |
  | `UK: BBCOneHD` | 369 | 2,584 |
  | `UK: BBCONE` | 2,203 | 2,215 |
  | `GBR\| BBC One` | 2,577 | 2,626 |
  | `BBC One` in `▬▬▬ UK ▬▬▬` | 2,424 | 2,593 |
  | `Main Event` in `UK \| Sky Sports`, where the name has such words | 1,810 | 2,478 |
  | six ways mixed in one list | 2,160 | 2,612 |

* **Two public playlists without their guide IDs.** Sorted by country, 3,535 of 12,662
  channels had a guide (2,951 before), and by kind 2,550 of 11,740 (2,084).
* **Names in other scripts.** 851 channels of 42 countries under 1,004 names in Arabic,
  Cyrillic, Greek, Hebrew, Chinese, Japanese, Korean, Thai and Georgian letters: 712 names
  have a guide, and 555 had one with the engine of the same morning. Under the channels'
  Latin names it is 709 and 632. For 642 names both ways lead to the same guide. Of 88
  changed rows, judged in two rounds by someone who knew nothing of the changes, 85 were
  right, one was wrong (since repaired), one leads from a closed channel to the one in its
  place on purpose, and one couldn't be told (its name is no longer in the table).
* **American stations by their cities.** Of 308 channels of 48 cities 298 have a guide with
  their whole name, "US: ABC 7 Chicago". As "ABC 7" in "US | Chicago" all 298 get the same
  one, and as "ABC" in "Chicago" 292. Before, none did.
* **A list whose makers also say what is on.** Of 950 channels of Australia and New Zealand
  146 have a guide (72 before). Most others are internet channels that no source lists. 116
  guides could be compared, and 109 show the same programmes at the same time. Five are
  channels of a single show ("Hell's Kitchen") that each service begins at other minutes.
  One has another city's hours, and "Travel Australia" has the Travel Channel's guide.
* **Three looks by someone who knew nothing of the changes**, at 217 rows of all these lists.
  Of 193 new guides 187 were right, two were wrong (both repaired: "CNBC Indonesia" had
  CNBC Asia's), and four couldn't be told. Of 24 that were gone 14 had been wrong.
* **Broken files.** Nearly all of 80 odd and broken forms of M3U playlists, server answers
  and tables are read. 379,000 files with random damage stopped nothing, nor did 8,400 lists
  with senseless names.
* **Small and large lists.** With four channels or more a list gets 95 to 100 % of the
  guides that the same channels get in a long one, with one or two 73 to 90 %. 120,000
  channels took ten and a half minutes and 4.6 GB of memory. A file of 306 MB with a million
  movies is read in 5.5 seconds and 64 MB.

## What it doesn't do

* A list of many countries without any sign of them gets few guides. A wrong guide
  is worse than none.
* It doesn't ask the provider for anything. Names of games that are in a
  provider's own guide need `--provider-guide`.
* It doesn't remember a list. Our own servers' builds also have the Sheet's
  choices, the history of event names and the last guide's hours.
