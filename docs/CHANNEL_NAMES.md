# The name a viewer reads

Providers dress their channel names up: `|UK| SKY SPORTS NEWS ᶠᴴᴰ`,
`US abc 7 (WABC) New York`, `24/7: Friends`. The guide build works out each
channel's own name, and every app shows that. Apps do not work it out for
themselves.

`EPG/server_X_metadata.json.gz`, `streamMetadata.<stream ID>`:

```json
{"channelName": "|UK| SKY SPORTS NEWS ᶠᴴᴰ", "displayName": "Sky Sports News"}
```

`channelName` is the provider's text, unchanged. `displayName` is left out where
it would be the same. A channel with several sources has one name, which also
stands in its `channelGroup.name`.

## What apps must do

- **Check the name first.** Providers rename event channels during the day and
  reuse stream IDs. Use `displayName` only while the server's current name still
  equals `channelName`; otherwise clean the current name in the app.
- **Only for the screen.** Matching, saved favourites, history and hidden
  channels go by stream ID and the provider's own name.
- **Search finds both**, the shown name and the provider's.

TiviMate reads the provider's names and is unchanged. It finds a channel without an
ID by its name, so its file writes `UK: BBC  3 HD` with both spaces, as the provider
does, and once more with one. Behind channels of one name the app writes their
country: [CHANNEL_COUNTRIES.md](CHANNEL_COUNTRIES.md).

## In the guide itself

A channel without a schedule shows its own name as the programme. That line is
the shown name too, in the app and in TiviMate: "GNN News", not "Pak Gnn News".
The note behind the dot, the dashes of a heading and "24/7" stay out of it. An
announced game is named as the shown name writes it, once and without its
service: `ESPN+: A vs. B (A vs. B)` reads "Next game: A vs. B on Dec 30, 2026
7:01 PM EST" (`shown_channel_name` and `_event_in_shown_words` in
`scripts/build_epg_streaming.py`).

## Rules

`scripts/channel_names.py`, with what `provider_list_profile` learned about the
list: a label is what many different names of the list stand behind.

| Provider | Shown | Why |
| --- | --- | --- |
| `PL \| Canal+ \| Eurosport 1 HD` | Eurosport 1 | labels, packages and picture quality go |
| `OSN - KIDS UHD` | OSN Kids | a general word keeps its brand |
| `UK: BBC ONE (SCOTLAND)` | BBC One Scotland | a region, `+1`, West, a language or a number stays |
| `US abc 7 (WABC) New York` | ABC 7 New York | network, number, city |
| `US PBS (WNMU) MI` | PBS WNMU MI | the call sign stays only where nothing else names the station |
| `US (ESPN+ 154) \| NHL: OTT vs. BOS (OTT vs. BOS) (2026-10-05 19:30:40)` | ESPN+ 154: NHL: OTT vs. BOS | a slot, then its event without time stamp and repeats |
| `##### UK - UNITED KINGDOM #####` | — United Kingdom — | a heading in the list |
| `TR: TRT BELGESEL HD` | TRT Belgesel | capitals as other names and the guide catalogue write them |
| `PK \| Ary Digital HD` | ARY Digital | the lists and the guide catalogue vote on one way to write a channel |
| `PUNJABI-SINGER JAZ DHAMI HD` | Jaz Dhami | in 24/7 categories "Singer" and the like go, and a short word is a word; elsewhere it is an abbreviation |

**Two channels never lose what tells them apart.** Where two channels of one
category would read the same, each gets back what its provider tells them apart
by, behind a dot: `HBO · Canal+`, `Sport 1 · Germany`, `Comedy TV · 4K`. If their
texts do not differ in anything, they keep the same name.

More examples are in `tests/test_channel_names.py`. If a name reads wrong, look
for the rule that would mend all names like it, and add the example there.
