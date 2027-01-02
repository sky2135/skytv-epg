# The country of a channel

`EPG/server_X_metadata.json.gz`, `streamMetadata.<stream ID>.countries` holds
the country a channel is made for, as a two-letter code. The app writes it
behind channels of one name ("Discovery · UK") and uses it for what a viewer
likes to watch. No country is better than a wrong one: without it the app writes
nothing.

Providers use short codes as they like, so `scripts/channel_countries.py` reads
them the way the list itself uses them:

| Provider | Country | Why |
| --- | --- | --- |
| `IS - KAN 11` in `\|EU\| ISRAEL` | Israel | the folder writes the country that "IS" is short for |
| `AU - ORF 1` in `\|EU\| AUSTRIA` | Austria | the same; in `\|AU\| AUSTRALIA` it is Australia |
| `LAT - FOX` in `\|SA\| LATINO` | open | "SA" stands before Haiti, Suriname and others: a part of the world |
| `AZ - UTV` in `\|AF\| AZAM NETWORK` | open | "AZ" is short for a word of the folder that is no country |
| `TN - TUNISNA` in `\|AR\| TUNISA` | Tunisia | a misspelled country is one |
| `IN (TO) Star Plus` | India | "(TO)" stands behind many countries: who sells the channel |
| `MK: RS - NOVA SPORT` | Serbia | "MK" stands before several countries, so it sells them |
| `CA (PH) GMA Life TV` in `ASIA \| PHILIPPINES` | Philippines | two codes: the folder decides |
| `SW \| TV6` in `INT \| Scandinavia` | Sweden | the names behind "SW" are Sweden's channels |
| `AR - TOM AND JERRY`, public list: Dominican Republic | open | an Arabic folder; a channel of that name elsewhere is another one |

38 countries with few channels count by their names alone ("Chad", "Niger", "Gambia"),
because their codes mostly stand for something else: "TM" is Tamil and "TL" Telugu.
Words that nearly every list has in its folders explain no code: "GR" in "GR |
General" is Greece, and "LT" in "LT | Live TV" Lithuania.

A country a reviewer chose stays, and event channels are left alone. The build's
log counts the rows it changed (`correctedCountries`).

A code reads wrong? Look for the rule that would mend all names like it, and add
the example to `tests/test_channel_countries.py`. Do not add a provider's code
to a table; country names and standard codes may be added.
