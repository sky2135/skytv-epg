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

A record with `moreLanguages: true` says that it has several languages, of which
`languages` names one at most: "Harry Potter (2026) [MULTI]" beside "[ENG]". That
is a choice of its own, too, and comes behind the plain copy of the same language.
Rule 2 above compares only the named language.

**Picture** is one of: 4K (`4K`, `UHD`, `2160p`), Full HD, HD, SD or not
stated, cinema recording. That is also the order they are offered in. The title
counts before the category, except that either one can say "cinema recording":

- `HDCAM`, `HDTS`, `HDTC`, `CAMRIP`, `TELESYNC`, `TELECINE` and `PREDVD` say so
  anywhere.
- `CAM`, `TS` and `TC` are ordinary words too, so a title has to use them as a
  label: in brackets, after a bar, after the year, or as a code in front
  (`EN - CAM - Wicker (2026)`). "Court Cam" and "Cam (2018)" are names.

**Name on a card:** the title's own name and year. A card stands for every
copy, so what the server says about one of them is left out: a code in front
(`EN - `, `DE-TOP - `), and brackets or a part after a bar that hold only
language and picture words (`(Tam, Tel)`, `| HINDI`). Other brackets are part of
the name. An app may mark a card whose only copies are cinema recordings.

**Artwork:** the copies of a title share one poster, one background and one
picture for each episode, so an app downloads them once for all languages. The
guide settles which ([SHOW_EXTRAS.md](SHOW_EXTRAS.md)).

**Seasons:** the page of a show opens on its fullest copy in that language. If
another copy in the same language has a season that this one lacks, the page
shows that season too. The guide says which copy has it
([SHOW_EXTRAS.md](SHOW_EXTRAS.md)).

**Order of languages:** the viewer's languages as they chose them, then the
film's original language, then by name.

**What opens first:** the copy the viewer already started; otherwise the best
picture in the first language, and a cinema recording only when there is
nothing else in any of the viewer's languages.

**When a copy fails:** other copies in the same language, best picture first,
newest upload first. Never switch language, and never fall back to a cinema
recording, without asking. Keep the playing position.

Adult, PIN, language and hidden-category rules apply to each copy before the
copies are joined. Watch progress stays saved per copy.
