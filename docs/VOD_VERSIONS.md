# One card per movie or show

Servers list one title several times: 4K, dubbed, cinema recording. Apps show
one card, and the title page offers the versions. Everything needed is in the
published catalogue, so apps apply these rules themselves. Check an app against
`contracts/vod_versions_cases.json`.

**Same title**, within one server and one kind (movie or series):

1. The same positive `tmdbId`.
2. Without one: the same name, the same year and the same language. The name is
   compared without a leading code (`EN - `), capital letters and punctuation.
   Both `Name (2021)` and `Name - 2021` state a year. A title with no name
   before its year, or no year, stays on its own.

Two films can share a name and a year (`Leo`, 2023, in Tamil and in English),
so rule 2 never crosses languages, and a title without an ID never joins one
that has an ID.

**Language** is the record's `languages`. More than one is one choice of its
own ("Hindi, Tamil"). `und` is shown as "Other".

**Several sound tracks:** `Harry Potter (2026) [MULTI]` stands beside `Harry
Potter (2026) [ENG]`, and the catalogue often knows only English of both. The
English of such a copy can have a narrator, so it never counts as the plain one.
While a record has one language or none, and the provider says that the copy has
several, it is a choice of its own: "English and other languages", or "Several
languages" when none is known. The provider says so when

- the title has "multi" or "dual" before "audio", "lang" or "lingual" (`Multi
  Audio`, `DUAL.AUDIO`, `MultiLanguage`),
- a bracket or the part after the last bar, made only of language and picture
  words, holds `MULTI`, `DUAL` or two languages (`(Tamil+Telugu)`). A part about
  subtitles (`[MULTI-SUB]`) says nothing,
- the category has such a phrase (`VOD | MultiAudio`) and no bracket or part
  after a bar names a language. `KOREAN (MULTI LANGUAGE)` holds `Doctor Prisoner
  (Tamil)` and `Doctor Prisoner (Hindi)`.

Apps read this from the title and the category themselves. The catalogue has no
field for it, because a device reads a title file once and would never see the
field in the files it has. A copy whose sound tracks were read has all its
languages in the catalogue ([SKYTVPLAYER_CATALOG.md](SKYTVPLAYER_CATALOG.md))
and needs none of this.

**Picture** is one of: 4K (`4K`, `UHD`, `2160p`), Full HD, HD, SD or not
stated, low quality (`LQ`, `LQ720p`), cinema recording. That is also the order
they are offered in. Many new films come twice on one day, as `HQ` and as `LQ`,
so without that word the poor copy opened. The title counts before the category,
except that either one can say "cinema recording":

- `HDCAM`, `HDTS`, `HDTC`, `CAMRIP`, `TELESYNC`, `TELECINE` and `PREDVD` say so
  anywhere.
- `CAM`, `TS` and `TC` are ordinary words too, so a title has to use them as a
  label: in brackets, after a bar, after the year, or as a code in front
  (`EN - CAM - Wicker (2026)`). "Court Cam" and "Cam (2018)" are names.

**Name on a card:** the title's own name and year. A card stands for every
copy, so what the server says about one of them is left out:

- a code in front (`EN - `, `DE-TOP - `) or behind the year in brackets
  (`(2003) (US)`, `(1972) (D)`),
- brackets or a part after a bar that hold only language and picture words
  (`(Tam, Tel)`, `| HINDI`),
- what follows the year without brackets when it begins with such a word or with
  what lists write there: `(2023) LQ`, `(2012) BG-AUDIO`, `(2025) Polski`,
  `(2024) DOKUMENT`,
- in front of the year `4K`, `HEVC`, `HDRIP` and "Multi Audio" (`Romulus 4K
  (2024)`), and a sign without a purpose (`Monstrous - (2022)`).

A name all in capitals is written as others are (`THE FURTHER MIS-ADVENTURES OF
CLIFF BOOTH`). Abbreviations stay, and so does a single word of up to four
letters, because "KAOS" and "RRR" are written so.

The rest is part of the name. In front of the year `(US)` tells "The Traitors"
from the British show, and `UFC on ESPN 63 (2024) Prelims` is another part. An
app may mark a card whose only copies are cinema recordings. Where the year of
release stands beside the name, the name leaves its own year out: providers now
and then write another one.

**Copy on a card:** the one that the page opens (see "What opens first"), so
that the name is in the viewer's language: "Bad Day" and not "Zły dzień". A
service or a genre belongs to the title as a whole, whichever copy the catalogue
said it of. A category and the list of one language show a copy that stands
there. The place of the card in a row is still that of the title's best copy (of
a show the one with the most episodes, then the best picture, then the newest):
a show whose Hindi copy has a new episode is new for somebody who watches in
English too. Only a list from A to Z goes by the name on the card.

**Artwork:** the copies of a title share one poster, one background and one
picture for each episode, so an app downloads them once for all languages. The
guide settles which ([SHOW_EXTRAS.md](SHOW_EXTRAS.md)).

**Seasons:** the page of a show opens on its fullest copy in that language. If
another copy in the same language has a season that this one lacks, the page
shows that season too. The guide says which copy has it
([SHOW_EXTRAS.md](SHOW_EXTRAS.md)). Here "English and other languages" counts as
English. Of the plain copy and the one with other languages, the one that would
open gives way when it is known to have less than half of the other's episodes.

**Order of languages:** the viewer's languages as they chose them, then the
film's original language, then by name. A copy with several sound tracks stands
right behind the plain one. For somebody who wants Hindi before the language that
is known of it, it stands where Hindi does, behind a copy that surely is in
Hindi: of the labels that name English and other languages, 98 in 100 name Hindi.

**What opens first:** the copy the viewer already started; otherwise the best
picture in the first language, and a cinema recording only when there is
nothing else in any of the viewer's languages.

**When a copy fails:** other copies in the same language, best picture first,
newest upload first. Never switch language, and never fall back to a cinema
recording, without asking. Keep the playing position. After the plain copies
comes the one with several sound tracks, if it stands behind them: a film with a
narrator is better than none. It never gives way to a plain copy.

Adult, PIN, language and hidden-category rules apply to each copy before the
copies are joined. Watch progress stays saved per copy.
