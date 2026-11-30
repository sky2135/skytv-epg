# Original service directory v1

The optional series-manifest `originalPlatformIndex` is derived from final
normalized series records and final source-shard hashes. It adds no provider or
TMDB calls and changes no episode inventory, Home eligibility, playback identity,
schedule, request budget or verified cache. Mandatory schema 1 and series
metadata version 2 stay unchanged. Missing/null keeps ordinary browsing.

The index declares `schemaVersion:1`, `basis:"original_networks"`,
`classificationPolicy:1`, `complete:true`, and `entries`. Entries use stable
`tmdbNetworkId`, `name`, `type:"streaming_service"`, `catalogEditionCount`,
`verifiedWorkCount`, and `byLanguage`. Buckets include these counts,
`discoveryEligibleEditionCount`, ascending unique `shardOrdinals`, and optional
sealed `witnessIndex` references. Only explicit final service facts participate;
titles and names never establish or merge a service ID. Original service does
not prove current regional subscription availability.

Membership uses published edition `languages` and retains provenance. Original
language is not measured audio proof; unnamed multilingual tracks are not
invented. A record may be in multiple language/service buckets, so counts overlap.
`und` means unknown, not wildcard. Complete routes cover the entire catalog,
including titles beyond the first page, independent of Home eligibility.

## Identity and counts

`catalogEditionCount` counts source editions before viewer policy. Only exact
`matched_id`, `matched_search`, or `matched_poster` with canonical positive
decimal **string** `tmdbId` at most 1,000,000,000 establish optional-v1 TV work
identity. `no_match` and `unavailable` require null IDs. `reviewed_correction`
remains browseable but identity-unknown here, even with a reported ID: its separate
reviewed-registry proof is not carried. `matched_alias` is diagnostic-only.
Never use prefix matching or merge unknown identities by title, image or ID hint.

`verifiedWorkCount` counts distinct automatic-positive TV work IDs, a narrower
measure than the existing audit's reviewed-correction count.
`discoveryEligibleEditionCount` is the publisher subset with `adult:false` and
real positive available/stale provider inventory. Pending/unavailable records
remain available for deliberate browsing. None of these counts proves that a
service survives local language, hidden, blocked or parental rules. Apply local
edition admission before work deduplication and claim exact filtered counts only
after exhaustion.

## Metadata-only witnesses

Existing sealed references contain `file`, `sha256`, `compressedBytes`,
`uncompressedBytes`, and `recordCount`. Witness indexes use dataset
`vod-series-service-witness-index`; pages use `vod-series-service-witnesses`.
Headers bind schema 1, server, generation, network ID and language to the parent
manifest. Indexes declare complete coverage, total records and ordered pages;
pages declare page index, record count and items. Reference counts count pages
for an index and editions for a page. The parent owns child hashes; no circular
parent self-hash occurs.

Witnesses copy exact source identity, category, adult/language facts, reported
TMDB ID/status and all eight metadata-v2 fields, including explicit null for
unknown `airedEpisodeCount`. `seriesSource.shardOrdinal/shardSha256` binds the
detail locator to a final source reference. No episodes, episode files, legacy
`availableEpisodeCount`, provider playback URL or viewer state is projected.
Positive `discoveryAvailability` requires real provider inventory, never TMDB
episode totals. A witness always remains metadata-only, including when copied
server counts are positive or its copied inventory-complete flag is true.
Consumers resolve the exact source shard on detail opening; witnesses cannot
satisfy full-inventory, playback or Up Next shortcuts.

Supported display facts include bounded synopsis, public artwork and finite
ratings. Unsupported optional source display values are omitted without changing
the source record or disabling complete routes; a year-only premiere never gains
an invented month/day. Malformed supplied witness fields still fail validation.

## Bounds and fallback

| Limit | Maximum |
| --- | ---: |
| Services | 64 |
| Languages per service / total buckets | 64 / 4,096 |
| Source ordinal references | 65,536 |
| Canonical inline-index bytes | 262,144 |
| Candidate preview IDs per bucket | 12 |
| Service name code points | 100 |
| Page editions | 100 |
| Page compressed / expanded bytes | 262,144 / 2,097,152 |
| Witness-index compressed / expanded bytes | 524,288 / 4,194,304 |
| Pages per bucket | 4,096 |

Inline canonical bytes measure the entire supplied index object including braces,
before defaults or filtering, excluding field name, enclosing manifest, BOM and
newline. Encoding matches `json_bytes`: sorted ASCII keys, unchanged array order,
no whitespace, direct valid Unicode UTF-8, exact JSON control escaping and minimal
nonnegative integer tokens. Reject duplicate decoded keys, unknown fields and
invalid Unicode or number grammar. This is a semantic size bound, not a raw-span
or heap bound. Existing manifest preparse limits remain; child-specific compressed
and expanded bounds apply before parsing both cached and network children.

The publisher omits an invalid/oversized optional directory as a whole with a
bounded reason, never truncates complete coverage, and propagates I/O failures.
Validation and retention check every child seal, context and exact source
projection so accepted references cannot be pruned during preparation.

Consumers admit categories progressively from locally eligible witnesses. One
action shares at most four newly decoded units across languages, child indexes,
pages and raw fallback, including cached decodes, and returns at most 25 accepted
rows. Already-held immutable index reuse does not multiply the budget. Retain
continuation through rejected records and underfilled pages. Invalid/stale data
preserves All/provider browsing and must not trigger an eager whole-library scan
on Home. Complete routing is not an immediate-all-categories promise.
