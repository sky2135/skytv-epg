"""Trial, nothing is published: which channels without a logo get one by their own name and country."""
import collections, gzip, io, json, random, sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import channel_logos
from epg_catalog_stream import parse_all_sources_text
from channel_metadata_enrichment import normalize_name
from logo_enrichment import RegistryLogoIndex

SITE = "https://sky2135.github.io/skytv-epg/EPG/"
CATALOG = "https://epgshare01.online/epgshare01/epg_ripper_ALL_SOURCES1.txt"


def get(url):
    answer = requests.get(url, timeout=60, headers={"User-Agent": "SkyTV-EPG-Metadata/1.0"})
    answer.raise_for_status()
    return answer.content


def main():
    registry = RegistryLogoIndex.from_directory(Path(sys.argv[1]))
    ids = [entry.epg_id for entry in parse_all_sources_text(get(CATALOG)).entries]
    rows, missing = [], {}
    for server in ("server_1", "server_2", "server_3"):
        streams = json.loads(gzip.decompress(get(f"{SITE}{server}_metadata.json.gz")))["streamMetadata"]
        for stream, row in streams.items():
            rows.append({"server_id": server, "stream_id": stream, "channel_name": row["channelName"],
                         "category_name": row["providerCategory"]})
            if row.get("channelRole") == "linear" and not row.get("logoUrl"):
                missing[server, stream] = row
    names = channel_logos.read_names(rows, ids)
    raw = {row["id"]: row for row in json.loads((Path(sys.argv[1]) / "channels.json").read_text(encoding="utf-8"))}
    print("OWNERS", sum(bool(row.get("owners")) for row in raw.values()), "NETWORKS",
          sum(bool(row.get("network")) for row in raw.values()), "OF", len(raw))
    wanted = collections.defaultdict(list)
    for key in missing:
        if key in names and not registry.named(names[key].name, names[key].countries):
            wanted[names[key].name].append(key)
    spread = collections.defaultdict(set)
    for key, own in names.items():
        spread[own.name].add(own.countries[0] if len(own.countries) == 1 else "Arab")
    lines = []
    for name, keys in wanted.items():
        same = sorted(registry.registry.by_name.get(normalize_name(name), ()))
        logos = [channel for channel in same if channel in registry.by_channel]
        if logos:
            lines.append((len(keys), len(spread[name]), name, [
                [channel, "/".join((raw[channel].get("owners") or [])[:2]), raw[channel].get("network") or "",
                 int(channel in registry.by_channel), int(raw[channel]["closed"] is not None)]
                for channel in same[:9]]))
    lines.sort(key=lambda line: (-line[0], line[2]))
    print("ELSEWHERE names", len(lines), "rows", sum(line[0] for line in lines),
          "rows by server", dict(collections.Counter(key[0] for line in lines for key in wanted[line[2]])))
    for line in lines[:420]:
        print("WORLD", json.dumps(line, ensure_ascii=False))
    random.seed(7)
    return
    for server in ("server_1", "server_2", "server_3"):
        open_rows = [key for key in missing if key[0] == server]
        known = [key for key in open_rows if key in names]
        found = {key: hit for key in known if (hit := registry.named(names[key].name, names[key].countries))}
        print("COUNT", json.dumps({"server": server, "without": len(open_rows), "nameAndCountry": len(known),
                                    "registry": len(found), "channels": len(set(found.values()))}))
        print("FOLDERS", json.dumps(collections.Counter(
            missing[key]["providerCategory"] for key in found).most_common(40), ensure_ascii=False))
        rest = collections.Counter(missing[key]["providerCategory"] for key in known if key not in found)
        print("STILL", json.dumps(rest.most_common(40), ensure_ascii=False))
        for key in random.sample(sorted(found), min(260, len(found))):
            own, (channel, _url) = names[key], found[key]
            record = registry.registry.records[channel]
            print("ROW", json.dumps([server, key[1], missing[key]["channelName"], missing[key]["providerCategory"], own.name,
                                      own.countries[0] if len(own.countries) == 1 else "Arab", channel, record.name],
                                     ensure_ascii=False))
        for key in random.sample(sorted(set(known) - set(found)), min(60, len(set(known) - set(found)))):
            print("NONE", json.dumps([server, missing[key]["channelName"], missing[key]["providerCategory"], names[key].name,
                                       names[key].countries[0] if len(names[key].countries) == 1 else "Arab"],
                                      ensure_ascii=False))


main()
