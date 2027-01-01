# Provider availability recovery

The initial October 18, 2026 publication failure had two independent causes:

- Server 2 moved its XMLTV redirect to `epg-xml.dunze.org`. The configured
  provider returned that target, and a separate HTTPS request without account
  parameters returned XMLTV containing channel and programme elements.
- Server 1 returned 14,860 API records, including one incomplete channel
  identity. The strict inventory parser rejected the collection, and the
  authenticated M3U fallback returned HTTP 404. Both tested application
  identities received the same API results; changing request headers was not
  supported by the evidence.

The XMLTV downloader permits only the exact verified public hostname. External
requests use a fresh session without provider credentials, query parameters,
cookies or ambient authentication. Unknown hosts, insecure redirects and
lookalike domains remain rejected.

Inventory recovery handles only a small, explicit class of malformed records:
an exact positive numeric stream ID with blank channel-name fields. Recovery
is limited to ten records and one percent of the response. The remaining
records must pass the unchanged strict parser and credential checks. Missing
identities, conflicting IDs, untrusted values and larger corrupt collections
still stop ingestion or use the existing validated fallback.

An identified malformed record is quarantined for the current run. Its
authoritative Sheet row is preserved, excluded from matching and missing
reports, and disabled only in the effective publication snapshot. New malformed
records are never appended. It is not counted as a valid provider channel or
used to satisfy channel-count floors. The temporary restriction ends when the
provider returns a valid record; it does not create an OPEN alert requiring
manual closure. The workflow reports the aggregate quarantine count explicitly.

The independent health monitor continues to fail for unavailable providers,
stale publications and insufficient real future schedules. A successful build
must publish a new availability report before an older degraded report clears.

The manual **Diagnose provider transport** workflow uses existing repository
secrets for requests to configured provider endpoints. It prints only HTTP
statuses, row counts, fixed diagnostic codes and verified anonymous-host
evidence. It never logs provider response bodies, account values, channel
identities or credential-bearing URLs. Anonymous XMLTV sampling is a transport
check; the normal publication pipeline still validates the full guide.

A later refresh passed all three provider inventory and guide checks, then
stopped on HTTP 502 while loading Server 2 movie categories. Inventory and VOD
JSON reads now retry transient connection failures and HTTP 429/5xx responses
up to three total attempts, with one- and two-second delays. Each attempt
starts at the original configured endpoint and retains its credential,
redirect and byte-limit checks. Partial VOD downloads continue consuming the
same download budget across attempts.

Authentication failures, TLS validation failures, unsafe redirects, byte-limit
failures and invalid JSON or schema remain terminal. Exhausted retries still
fail the build and preserve the last successful publication; no old inventory
is relabelled as a successful fresh check.

## A newer file at the guide source

EPGShare holds only the next 23 to 24 hours of most Indian channels and writes
its files about twice a day. With one build a day, those channels ran out of
programmes every night: 351 schedules on 1,029 channels in the guide of
December 24, 2026.

`health.json` therefore names the date of the source file a guide was built
from (`guideSourceModifiedAt`), and the recovery job compares it with the
`Last-Modified` date the source reports. A newer file starts a live refresh in
`existing-mappings` mode: new programmes for the known channels, without the
Google Sheet writes and reviews of the daily build. No refresh starts while the
source is still writing (15 minutes), while a live refresh is active or started
recently, or after two tries for the same source file. The outcome is in the
job's report under `sourceRenewal`.

GitHub starts only three to five of the 24 daily runs this job asks for. That
is enough to pick up both files.

## A provider that turns this machine away

GitHub gives every run another machine. Servers 2 and 3 turn some of those
machines away for the whole run and let others in at the same minute: 7 of the
36 live refreshes between December 15 and 25, 2026 lost a provider that way
(server 2 six times, server 3 twice). A second try on the same machine never
helped. In the guide, the provider's event channels were then missing, because
their names change every day and are only trusted when they were read in that
run (1,552 on server 3), until the recovery job started another refresh four to
five hours later.

The live refresh therefore asks every provider for its category list first
(`scripts/provider_access.py`), about a minute after it started and before any
other work. When one turns it away, the refresh starts itself again with the
same inventory mode, which brings another machine, and cancels itself. The
input `moves` counts this. After two moves it goes on without the provider, as
a provider that is down turns every machine away; the recovery job stays
responsible for that case. If the new refresh can't be started or this one
can't be cancelled, nothing is lost: this one goes on.

A cancelled **Live EPG refresh** a minute or two long, followed by another one,
is this move. The step's log names each server and the status it answered with,
never its address.

## A provider that stays away for days

The movie and show build keeps each server's last good list, encrypted
(`scripts/private_vod_fallback.py`). A server that doesn't answer is published
from that list, and the others go on as usual. The list may be 14 days old:
`--fallback-max-age-hours` in `vod.yml`, the most that the script allows.

It was three days until January 1, 2027. Server 2 had then turned away every
GitHub machine since the evening before. After three days the whole build would
have stopped, also for the two servers that answered, while server 2's old list
stayed online anyway.

The limit is the same for every server. At least one of them still has to
answer, and a list is only used for the account it came from. A build that
reuses one says so in its summary, with the age. It doesn't fail before the 14
days are over, so a red run no longer tells after three days that somebody has
to look at a provider: the summary does, and `unavailableServers` in
`health.json`.
