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

## A logo by the channel's own name

A channel without a guide has no listing to take a logo from, and its whole
name, `IT - CINE 34 ᴴᴰ`, stands in no public list. Where no other source has a
logo, `scripts/channel_logos.py` takes the list's labels and marks off
([CHANNEL_NAMES.md](CHANNEL_NAMES.md)), asks which country the list means
([CHANNEL_COUNTRIES.md](CHANNEL_COUNTRIES.md)) and looks up, in this order:

1. The guide source's listing of that name in that country, for its logo only.
2. The one channel of that name in that country in the public registry.
3. For a name that the lists have in at least five countries, the registry's
   channels of that name anywhere. One company must own them in two countries,
   and nobody else more of them, or no second owner may be known. `Animal
   Planet` is such a brand. `UTV` is another company's channel in every country.
   From eight countries on, the American or British logo will do where the
   owners differ, as with `National Geographic`. A logo from the same part of
   the world comes first. A numbered channel, `Fox Sports 2`, must belong to
   a company that has the brand without the number.

Names of general words only, such as `Sport 1`, are never brands. Such a logo
fills a gap: it never replaces the provider's own icon and says nothing about
the guide. `logoProvenance.match` is then `own_name_and_country` or
`own_name_in_many_countries`.

## Guides, files and checks

Exact registry spelling aliases can improve EPGShare matching only when a
single same-country EPG identity exists. Canonical/relaxed collisions,
different editions and competing source IDs block the alias. The existing
current inventory, quarantine, source-catalog corroboration and informative
future-programme gates still apply. The registry never supplies a schedule.

`EPG/server_N_epg.json.gz` keeps the original three-item tuples. Rich source
facts are in the opt-in object-row v2 feed documented in
[LIVE_PROGRAMME_V2.md](LIVE_PROGRAMME_V2.md). The SkyTVPlayer catalog keeps
`epg.programme` on v1 and advertises v2 separately as `epg.programmeRich`.
Clients must explicitly implement v2 before consuming that reference.

The pre-deployment auditor checks compressed checksums, sizes, server/time
and mapping parity, exact projection of v2 back to v1, logo parity and field
counts. Aggregate production measurements are published at
`reports/live_enrichment.json`. Real programme detail counts exclude
synthetic guides. Synthetic coverage is never counted as a real schedule.

Public registry documentation: <https://github.com/iptv-org/api>.
The registry cache records source URLs, fetch time and SHA-256 checksums.
