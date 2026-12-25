"""Trial, nothing is published: which channels without a logo get one by their own name and country."""
import collections, gzip, io, json, random, sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import channel_logos
from epg_catalog_stream import parse_all_sources_text
from generate_missing_icon_overrides import own_name_logo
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
    many = channel_logos.in_many_countries(names.values())
    print("MANY", len(many))
    for server in ("server_1", "server_2", "server_3"):
        found = {key: hit for key in missing if key[0] == server and key in names
                 and (hit := own_name_logo(names[key], {}, {}, registry, many.get(names[key].name, 0)))}
        wide = {key: hit for key, hit in found.items() if "the same name in" in hit[0]}
        print("COUNT", json.dumps({"server": server, "without": sum(key[0] == server for key in missing),
                                    "registry": len(found) - len(wide), "brand": len(wide)}))
    brands = collections.Counter(
        (names[key].name, many[names[key].name], hit[0].split("; ")[0]) for key in missing if key in names
        and (hit := own_name_logo(names[key], {}, {}, registry, many.get(names[key].name, 0))) and "the same name in" in hit[0])
    for (name, countries, note), rows in brands.most_common():
        print("WIDE", json.dumps([name, countries, rows, note], ensure_ascii=False))
    from channel_metadata_enrichment import normalize_name
    for name in ("fox sports", "fox sports 2", "dazn", "dazn 5", "hbo", "hbo 3", "history", "history 2", "cinemax 2", "eurosport 2"):
        print("WHO", name, json.dumps([[channel, *registry.registry.records[channel].companies] for channel in sorted(
            registry.registry.by_name.get(normalize_name(name), ()))][:12], ensure_ascii=False))
    random.seed(23)
    chosen = sorted(key for key in missing if key in names and names[key].name in many)
    for key in random.sample(chosen, min(500, len(chosen))):
        hit = own_name_logo(names[key], {}, {}, registry, many[names[key].name])
        if hit and "the same name in" in hit[0]:
            print("BRANDROW", json.dumps([key[0], missing[key]["channelName"], missing[key]["providerCategory"], names[key].name,
                                           hit[0].split("iptv-org: ")[1].split(",")[0]], ensure_ascii=False))
    left = collections.Counter(names[key].name for key in missing if key in names and names[key].name in many
                               and not own_name_logo(names[key], {}, {}, registry, many[names[key].name]))
    print("LEFT", json.dumps(left.most_common(80), ensure_ascii=False))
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
