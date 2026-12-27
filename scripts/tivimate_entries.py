"""Write each guide once into TiviMate's file, although many channels and names lead to it.

TiviMate looks for a playlist's ID among the IDs of the file. When it isn't there, or the
playlist has none, it looks for the channel's name among the names. (Seen on a real
TiviMate on 25 December 2026.) So one entry that carries every name of a guide serves all
of its channels, and a copy of the guide under each name is not needed.

The playlist's own IDs stay. A channel is found by them at once after the provider has
renamed it, and so is one that the provider sends to a viewer but not to this guide.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import replace
from typing import Any, NamedTuple

Guide = tuple[str, str]

# A guide with more names gets a further entry, so that no single one becomes unusually long.
MAX_NAMES = 12


class PlaylistChannel(NamedTuple):
    playlist_id: str  # empty when the playlist has none
    name: str
    guide: Guide

    @property
    def only_its_name(self) -> bool:
        """Whether the ID is the channel's name once more: "US NBC 23 (KNDO) Yakima (H)". No other channel has it."""
        name, playlist_id = ("".join(filter(str.isalnum, text.casefold())) for text in (self.name, self.playlist_id))
        return " " in self.playlist_id and bool(name) and playlist_id.startswith(name)


def _in_file_order(channel_id: str) -> tuple[str, str]:
    return channel_id.casefold(), channel_id


def _guide(entry: Any) -> Guide:
    return entry.source_key, entry.channel_key


def found_in(entries: Mapping[str, Any]) -> dict[str, Any]:
    """What TiviMate finds: every ID and every name of the file with its entry.

    An ID goes before a name, and a name in two entries leads to the first of the file.
    """

    names: dict[str, Any] = {}
    for channel_id in sorted(entries, key=_in_file_order):
        for name in entries[channel_id].display_names:
            names.setdefault(name, entries[channel_id])
    return {**names, **entries}


def one_entry_per_guide(
    entries: Mapping[str, Any], channels: Iterable[PlaylistChannel],
) -> dict[str, Any]:
    """The entries to write, so that every channel of the playlist finds the guide it found before, or its own.

    A name that is a channel's own leads to that channel's guide only. An ID of the playlist leads to the
    guide of its channels, also when the guide source has another one by that ID. It goes when it is only
    the channel's name once more, and when its channels have different guides. Then the name decides, as
    long as it leads to a guide.
    """

    channels = list(channels)
    by_guide: dict[Guide, list[Any]] = defaultdict(list)
    for channel_id in sorted(entries, key=_in_file_order):
        by_guide[_guide(entries[channel_id])].append(entries[channel_id])

    guides_of: dict[str, set[Guide]] = defaultdict(set)
    for channel in channels:
        if channel.playlist_id in entries and channel.guide in by_guide:
            guides_of[channel.playlist_id].add(channel.guide)
    own_ids: dict[Guide, list[str]] = defaultdict(list)
    for playlist_id in sorted({channel.playlist_id for channel in channels if not channel.only_its_name}, key=_in_file_order):
        if len(guides_of.get(playlist_id, ())) == 1:
            own_ids[next(iter(guides_of[playlist_id]))].append(playlist_id)
    taken = {playlist_id for ids in own_ids.values() for playlist_id in ids}

    kept: dict[str, Any] = {}
    for guide, copies in by_guide.items():
        # Without an ID of the playlist the one of the guide source, which stays the same from update to update.
        # Last an ID that would lead one of its channels to another's guide.
        spare = sorted((entry for entry in copies if entry.channel_id not in taken),
                       key=lambda entry: (entry.channel_id in guides_of, entry.entry_type != "canonical_epg_id"))
        ids = own_ids[guide] + [entry.channel_id for entry in spare]
        if not ids:  # its only ID leads to the guide of the channels that have it, and no other channel has this one
            continue
        names = sorted({name for entry in copies for name in entry.display_names
                        if name not in entries or _guide(entries[name]) == guide}, key=_in_file_order)
        share = max(MAX_NAMES, -(-len(names) // len(ids)))
        icon = next((entry.icon_url for entry in copies if entry.icon_url), "")
        for number, channel_id in enumerate(ids[:max(1, len(own_ids[guide]), -(-len(names) // share))]):
            entry = entries[channel_id] if _guide(entries[channel_id]) == guide else copies[0]
            kept[channel_id] = replace(
                entry, channel_id=channel_id, icon_url=entry.icon_url or icon,
                display_names=set(names[number * share:(number + 1) * share]) or {channel_id})

    found = found_in(kept)
    for channel in channels:
        copy = entries.get(channel.playlist_id)
        if copy is None or channel.playlist_id in kept:
            continue
        by_name = found.get(channel.name)
        if by_name is None or _guide(by_name) not in (_guide(copy), channel.guide):
            kept[channel.playlist_id] = replace(copy, display_names={channel.playlist_id})
    return kept
