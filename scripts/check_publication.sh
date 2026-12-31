#!/usr/bin/env bash
# Validate each independently built component and their final composition.
set -euo pipefail
component="${1:?expected live, vod, or all}"
[[ "$component" == live || "$component" == vod || "$component" == all ]]
if [[ "$component" != vod ]]; then
  test -s public/health.json
  test -s public/epg/index.json
  test -s public/EPG/index.json
  test -s public/EPG/taxonomy.json
  for server in server_1 server_2 server_3; do
    test -s "public/epg/${server}_tivimate.xml.gz"
    for kind in epg epg_v2 metadata; do
      test -s "public/EPG/${server}_${kind}_manifest.json"
      # The website goes without the rich guide (publication_snapshots.py); the build that made it checks it here.
      if [[ "$component" == all && "$kind" == epg_v2 ]]; then continue; fi
      test -s "public/EPG/${server}_${kind}.json.gz"
      gzip -cd -- "public/EPG/${server}_${kind}.json.gz" | jq --stream empty
    done
    # Optional feed: snapshots published before it existed remain valid.
    sports="public/EPG/${server}_live_sports.json"
    if [[ -e "$sports" ]]; then
      jq -e '.schemaVersion == 1 and (.events | type == "array")' "$sports" > /dev/null
    fi
  done
  # One programme the app can't use, and it throws the whole guide away.
  python scripts/app_guide_check.py --public-dir public
  # Optional, like the sports feed; every published summary set is checked in full.
  python scripts/programme_summaries.py validate --epg-dir public/EPG
fi
if [[ "$component" != live ]]; then
  # The live guide goes online beside the lists that are there already. Those were compared with their source by the
  # build that made them ("vod"). Today's rules may be others, and must not keep the live guide from being published.
  made=()
  if [[ "$component" == all ]]; then made=(--published); fi
  python scripts/build_vod_catalogs.py --validate-only \
    --expected-server server_1 --expected-server server_2 --expected-server server_3 \
    --output-dir public/VOD "${made[@]}"
  app_check=(python scripts/build_skytvplayer_catalog.py --validate-only --output-dir public/skytvplayer "${made[@]}")
  if [[ "$component" == all ]]; then app_check+=(--epg-dir public/EPG); fi
  "${app_check[@]}"
  # Optional remains compatible when absent; every advertised graph is strict.
  python scripts/series_resume_publication.py validate --app-dir public/skytvplayer "${made[@]}"
  python scripts/opensubtitles_links.py validate --output-dir public/skytvplayer
  python scripts/library_files.py validate --app-dir public/skytvplayer "${made[@]}"
  python scripts/show_extras.py validate --app-dir public/skytvplayer
  python scripts/title_lists.py validate --app-dir public/skytvplayer "${made[@]}"
fi
find public -type f -name '*.gz' -print0 | xargs -0 --no-run-if-empty -n 100 -P "$(nproc)" gzip -t --
PUBLICATION_COMPONENT="$component" python - <<'PY'
import json
import os
from pathlib import Path
component = os.environ['PUBLICATION_COMPONENT']
paths = []
if component != 'vod':
    paths += [Path('public') / p for p in ('health.json', 'epg/index.json', 'EPG/index.json', 'EPG/taxonomy.json')]
    for server in ('server_1', 'server_2', 'server_3'):
        paths += [Path(f'public/EPG/{server}_{kind}_manifest.json') for kind in ('epg', 'epg_v2', 'metadata')]
        paths += [Path(f'public/reports/{server}/{server}_{kind}.json') for kind in ('tivimate_manifest', 'validation')]
if component != 'live':
    paths += [Path('public/VOD/index.json'), Path('public/skytvplayer/index.json')]
for path in paths:
    if not isinstance(json.loads(path.read_text(encoding='utf-8')), dict):
        raise SystemExit(f'{path} is not a JSON object')
PY
if find public -type l -print -quit | grep -q .; then
  echo '::error::Pages output contains a symbolic link.'; exit 1
fi
if find public -type f -links +1 -print -quit | grep -q .; then
  echo '::error::Pages output contains a hard-linked file.'; exit 1
fi
# GitHub allows a website 1 GB, which is 953 MiB. Above our limit nothing goes online any more, the live guide included.
public_kib="$(du -sk public | awk '{ print $1 }')"
echo "The files take up $(( public_kib / 1024 )) of 950 MiB."
if (( public_kib > 950 * 1024 )); then
  echo '::error::The website would be larger than 950 MiB.'; exit 1
elif (( public_kib > 900 * 1024 )); then
  echo "::warning::The website takes up $(( public_kib / 1024 )) of 950 MiB. Above that no guide goes online any more."
fi
