# TiviMate's guide file

`epg/server_N_tivimate.xml.gz` is what a viewer enters as the guide's address in TiviMate.
The SKYtv app reads other files.

## How TiviMate finds a channel's guide
1. By the ID that the provider's playlist gives the channel, among the IDs of the file.
2. When that ID isn't in the file, or the playlist gives none, by the channel's name among the
   names (`<display-name>`) of the file. A channel of the file can have many.

Both were seen on a real TiviMate on 25 December 2026, with a small test guide.

## One entry for each guide
`tivimate_entries.one_entry_per_guide` writes a guide once, with the names of all channels that have
it ("US: ESPN HD", "US: ESPN FHD"). Before, it stood in the file under every name and every ID, two
to four times on average.

- The playlist's own IDs stay, each with a copy. By its ID a channel is found at once after the
  provider has renamed it, and so is one that the provider sends to a viewer but not to this guide.
- An ID that is only the channel's name once more goes, "US NBC 23 (KNDO) Yakima (H)". No other
  channel has it, and the name leads to the same guide. Renamed, such a channel is found again with
  the next guide.
- An ID leads to the guide that its channels have in the app, also when the guide source calls another
  listing so ("Newsmax.us"). When the provider gave one ID to channels with different guides, it goes too
  and the names decide: KCAL 9 of Los Angeles has the ID of KCBS 2 on server 2.
- An ID stays in any case where the name would lead to a wrong guide or to none.
- A channel's own name leads only to its own guide.
- No entry has more than 12 names. A guide with more gets a second entry.
- A name with two spaces is written as it is, and once more with a single one.

| 26 December 2026 | Programmes before | after | Opened | after | Download | after |
|---|---|---|---|---|---|---|
| Server 1 | 1.15 million | 0.54 | 455 MB | 202 MB | 28 MB | 23 MB |
| Server 2 | 2.02 million | 0.56 | 797 MB | 212 MB | 37 MB | 25 MB |
| Server 3 | 1.58 million | 0.71 | 576 MB | 245 MB | 37 MB | 30 MB |

`reports/server_N/server_N_guide_link_health.csv` says for each channel how TiviMate finds it:
`provider_epg_id_status` is `bound` by its ID, `found_by_name` by its name.
