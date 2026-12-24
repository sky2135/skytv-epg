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

**Picture** is read from the title, then the category: cinema recording (`CAM`,
`HDCAM`, `HDTS`, `TELESYNC`), 4K (`4K`, `UHD`, `2160p`), Full HD, HD, SD, or not
stated. Order: 4K, Full HD, HD, not stated or SD, cinema recording.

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
