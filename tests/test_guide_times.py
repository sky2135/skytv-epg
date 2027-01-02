"""Short guides, guides by a wrong clock, and programmes listed twice."""
from __future__ import annotations

import dataclasses
import itertools
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import doubled_programmes
import guide_lengthening
import listing_clocks
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000 - 1_800_000_000 % 3600
HOUR = 3600
SHOWS = (
    "Breakfast", "Garden", "Headlines", "Doctors", "Quiz Night", "Harbour Police", "Late Film", "Orchestra",
    "Space Diary", "Castles", "Cooking Together", "Desert Race", "Weather", "Puppets", "Antiques", "Volcano",
    "Courtroom", "Jazz Club", "Lighthouse", "Football", "Painters", "Submarine", "Farmers", "Mountain Rescue",
    "Comedy Hour", "Planets", "Detectives", "Wedding", "Railways", "Penguins", "Fashion", "Museum", "Boats",
    "Chemistry", "Island Life", "Elections", "Ballet", "Beekeepers", "Motorbikes", "Fairy Tales", "Skating",
    "Philosophy", "Bakers", "Glaciers", "Gladiators", "Tango", "Astronauts", "Vineyards", "Robots", "Samurai",
)


def guide(first=-2, count=30, *, late=0, titles=SHOWS):
    """Hourly programmes, ``late`` hours after they are really on."""
    return [(int(NOW + (hour + late) * HOUR), int(NOW + (hour + 1 + late) * HOUR), f"{titles[hour % len(titles)]}")
            for hour in range(first, first + count)]


def a_day_late(programmes, last=20, again=6):
    """The listing breaks off at ``programmes[last]``, prints the evening again and goes on a day late."""
    late = [(start + 24 * HOUR, stop + 24 * HOUR, title) for start, stop, title in programmes[last + 1 - again:]]
    start, _, title = programmes[last]
    return [*programmes[:last], (start, late[0][0], title), *late]


class ComparisonTests(unittest.TestCase):
    def test_the_same_programmes_at_the_same_time_are_the_same_channel(self):
        own = [(start, stop, f"Live: {title.upper()}") for start, stop, title in guide(count=8)]
        found = guide_lengthening.compare(own, guide())
        self.assertTrue(found.same_clock)
        self.assertEqual((found.compared, found.agreeing), (8, 8))

    def test_a_fixed_difference_is_a_wrong_clock(self):
        found = guide_lengthening.compare(guide(count=10, late=1), guide())
        self.assertEqual((found.same_clock, found.clock_error), (False, -HOUR))
        found = guide_lengthening.compare(guide(count=10, late=-5.5), guide(first=-12, count=48))
        self.assertEqual(found.clock_error, 11 * HOUR // 2)

    def test_the_hour_at_which_most_of_it_fits(self):
        """Programmes of two hours that are listed by the hour fit to one half an hour late as well."""
        titles = [show for show in SHOWS for _ in range(2)]
        late = guide(late=1, titles=titles)
        self.assertTrue(guide_lengthening.compare(late, guide(titles=titles)).same_clock)
        self.assertEqual((-HOUR,), guide_lengthening.hours_that_fit(late, guide(titles=titles)))
        for own, hours in ((guide(), (0,)), (guide(late=-5.5), (11 * HOUR // 2,)), (guide(titles=SHOWS[::-1]), ()), ([], ()),
                           # So few programmes can confirm an hour, but show no other.
                           (guide(count=5), (0,)), (guide(count=5, late=1), ()), (guide(count=6, late=1), (-HOUR,))):
            self.assertEqual(hours, guide_lengthening.hours_that_fit(own, guide(first=-12, count=48)), own[:1])
        # Half of the programmes confirm an hour, but show no other.
        for late, hours in ((0, (0,)), (1, ())):
            half = [(start, stop, title if number % 2 else "Shopping") for number, (start, stop, title) in enumerate(guide(count=14, late=late))]
            self.assertEqual(hours, guide_lengthening.hours_that_fit(half, guide(first=-12, count=48)))
        # A channel that repeats two programmes all day can't tell, and says so.
        repeats = ("Weather Live", "Storm Report")
        self.assertEqual([0, -2 * HOUR, 2 * HOUR], sorted(
            guide_lengthening.hours_that_fit(guide(titles=repeats), guide(titles=repeats)), key=lambda hour: (abs(hour), hour))[:3])

    def test_too_little_or_repeated_programmes_prove_no_wrong_clock(self):
        self.assertEqual(guide_lengthening.compare(guide(count=5, late=1), guide()).clock_error, 0)
        repeats = ("Weather Live", "Storm Report")
        found = guide_lengthening.compare(guide(count=12, late=1, titles=repeats), guide(titles=repeats))
        self.assertEqual(found.clock_error, 0)

    def test_another_channel_stays_another_channel(self):
        found = guide_lengthening.compare(guide(count=8), guide(titles=("Boxing", "Chess", "Golf")))
        self.assertEqual((found.same_clock, found.clock_error), (False, 0))
        self.assertEqual(guide_lengthening.compare(guide(), []), guide_lengthening.Agreement(0, 0))

    def test_one_channel_in_two_scripts_is_told_by_its_times(self):
        telugu = [(start, stop, "వార్తలు") for start, stop, _ in guide()]
        self.assertTrue(guide_lengthening.same_broadcast(guide(), telugu))
        self.assertFalse(guide_lengthening.same_broadcast(guide(), guide(titles=("Boxing", "Chess", "Golf"))))
        half_past = [(start + HOUR // 2, stop + HOUR // 2, title) for start, stop, title in telugu]
        self.assertFalse(guide_lengthening.same_broadcast(guide(), half_past))
        self.assertFalse(guide_lengthening.same_broadcast(guide(count=4), telugu))
        self.assertFalse(guide_lengthening.same_broadcast([], telugu))

    def test_times_that_fit_at_any_hour_prove_no_clock(self):
        """Egypt's drama channels begin a programme on every hour."""
        self.assertTrue(guide_lengthening.fits_at_other_hours(guide(), guide(late=2)))
        lengths = (25, 50, 80, 30, 95, 45)
        telling = [(NOW + 60 * (sum(lengths) * (index // 6) + sum(lengths[:index % 6])), 0, "") for index in range(40)]
        self.assertFalse(guide_lengthening.fits_at_other_hours(telling, telling))

    def test_lengthening_goes_on_where_the_own_guide_stops(self):
        own = guide(count=8)
        longer = guide_lengthening.lengthen(own, guide())
        self.assertEqual(longer, guide())
        self.assertEqual(guide_lengthening.lengthen(own, guide(titles=("Boxing", "Chess", "Golf"))), own)
        # The programme on at that moment is cut to fit; ten minutes more of the last one are dropped.
        end = own[-1][1]
        later = guide_lengthening.later_programmes(own, [(end - HOUR, end + HOUR, "Long Film"), (end + HOUR, end + 2 * HOUR, "News")])
        self.assertEqual(later, [(end, end + HOUR, "Long Film"), (end + HOUR, end + 2 * HOUR, "News")])
        self.assertEqual(guide_lengthening.later_programmes(own, [(end - HOUR, end + 600, own[-1][2])]), [])


class TwinTests(unittest.TestCase):
    """Whether a listing under another name is the same channel."""

    OWN = guide(count=12)

    def test_the_same_day_is_the_same_channel(self):
        self.assertEqual(guide_lengthening.twin(self.OWN, {"CTV.Wild.ca": guide(count=60)}), "CTV.Wild.ca")
        self.assertEqual(guide_lengthening.twin(self.OWN, {}), "")

    def test_most_of_the_day_is_not_enough(self):
        """A region shows its network's programmes, except in its own hours."""
        region = [*self.OWN[:9], *guide(first=7, count=3, titles=("Regional News", "Local Magazine", "Our Village"))]
        self.assertEqual(guide_lengthening.twin(region, {"Network.dk": guide(count=60)}), "")

    def test_a_listing_with_more_in_it_is_another_one(self):
        """Every own programme stands there, but half of what it shows is missing in the guide."""
        between = [(start + HOUR // 2, stop, f"Short {title}") for start, stop, title in guide(count=60)]
        self.assertEqual(guide_lengthening.twin(self.OWN, {"Busy.be": sorted(guide(count=60) + between)}), "")

    def test_one_programme_all_day_proves_nothing(self):
        self.assertEqual(guide_lengthening.twin(
            guide(count=12, titles=("Teleshopping",)), {"Shop.de": guide(count=60, titles=("Teleshopping",))}), "")

    def test_listings_that_fit_equally_well_must_go_on_alike(self):
        other = [*guide(count=12), *guide(first=10, count=20, titles=("Boxing", "Chess", "Golf"))]
        self.assertEqual(guide_lengthening.twin(self.OWN, {"A.us": guide(count=60), "B.us": other}), "")
        self.assertEqual(
            guide_lengthening.twin(self.OWN, {"A.us": guide(count=30), "B.us": guide(count=60)}), "B.us")

    def test_the_channels_own_listing_can_speak_against_its_guide(self):
        wrong, right = guide(count=60, titles=("Boxing", "Chess", "Golf")), guide(count=60)
        self.assertTrue(guide_lengthening.another_channel(self.OWN, [wrong]))
        self.assertFalse(guide_lengthening.another_channel(self.OWN, [wrong, right]))
        self.assertFalse(guide_lengthening.another_channel(self.OWN, []))


class DoubledTests(unittest.TestCase):
    @staticmethod
    def entry(start, stop, title, described=False):
        return doubled_programmes.Entry(start * 60, stop * 60, title, described)

    def dropped(self, *entries):
        return [entry.title for entry in doubled_programmes.doubled(entries)]

    def test_the_better_of_two_copies_stays(self):
        entry = self.entry
        self.assertEqual(self.dropped(entry(0, 60, "Tuzlu Kahve"), entry(0, 62, "Tuzlu Kahve (Dizi)", True)), ["Tuzlu Kahve"])
        self.assertEqual(self.dropped(entry(0, 60, "THE TRAIN"), entry(0, 60, "The Train")), ["THE TRAIN"])
        self.assertEqual(self.dropped(entry(0, 54, "First", True), entry(5, 59, "Second", True)), ["Second"])

    def test_a_block_over_its_parts_goes(self):
        entry = self.entry
        parts = [entry(0, 3, "Zoo"), entry(3, 6, "Friends"), entry(6, 11, "Train")]
        self.assertEqual(self.dropped(entry(0, 12, "ZOO, FRIENDS, TRAIN"), *parts), ["ZOO, FRIENDS, TRAIN"])

    def test_ordinary_overlaps_and_short_inserts_stay(self):
        entry = self.entry
        self.assertEqual(self.dropped(entry(0, 60, "Film"), entry(55, 90, "News"), entry(90, 95, "Weather")), [])
        self.assertEqual(self.dropped(entry(0, 120, "Film"), entry(50, 55, "News"), entry(55, 60, "Weather")), [])
        # Two copies of one half don't fill the whole.
        self.assertEqual(self.dropped(entry(0, 120, "Film"), entry(0, 60, "Part"), entry(0, 60, "Part 1")), ["Part 1"])


class ListingClockTests(unittest.TestCase):
    LISTING = listing_clocks.Listing("late.rs", ".rs", ("pictures.example",), -HOUR, others=r"\(RS\)")

    def errors(self, late=1, twins=3, proven=()):
        schedules = {f"Channel.{n}.rs": guide(late=late) for n in range(5)}
        schedules |= {f"Channel.{n}.(RS).rs": guide() for n in range(twins)}
        return listing_clocks.clock_errors(
            dict.fromkeys(schedules, "https://pictures.example/logo.png"),
            lambda epg_id: [epg_id.replace(".rs", ".(RS).rs")],
            lambda epg_id: schedules.get(epg_id, ()), (self.LISTING,), proven)["late.rs"]

    def test_the_whole_listing_moves_while_its_error_shows(self):
        seconds, channels, counts = self.errors()
        self.assertEqual(seconds, -HOUR)
        self.assertEqual(channels, {f"Channel.{n}.rs" for n in range(5)})
        self.assertEqual(counts, {"channels": 5, "comparedChannels": 3, "confirmingChannels": 3})

    def test_a_repaired_or_unproven_listing_stays(self):
        self.assertEqual(self.errors(late=0)[0], 0)
        self.assertEqual(self.errors(twins=1)[0], 0)

    def test_what_the_daily_job_proved_holds_until_something_contradicts(self):
        """A build reads too few channels to compare some listings, as with zee5.com on 1 January 2027."""
        for twins in (0, 1):
            self.assertEqual(self.errors(twins=twins, proven={"late.rs"})[0], -HOUR)
        self.assertEqual(self.errors(twins=1, late=0, proven={"late.rs"})[0], 0)  # repaired since then
        self.assertEqual(self.errors(twins=1, proven={"other.rs"})[0], 0)

    def test_a_channel_of_another_wrong_listing_is_no_witness(self):
        """On 1 January 2027 Luxembourg's listing was not moved: its only witnesses stood in Serbia's, an hour late as well."""
        schedules = {f"Channel.{n}.{land}": guide(late=1) for n in range(3) for land in ("rs", "lu")}
        schedules |= {f"Channel.{n}.(RS).rs": guide() for n in range(3)}
        found = listing_clocks.clock_errors(
            dict.fromkeys(schedules, "https://pictures.example/logo.png"),
            lambda epg_id: [epg_id.replace(".lu", ".rs") if epg_id.endswith(".lu") else epg_id.replace(".rs", ".(RS).rs")],
            lambda epg_id: schedules.get(epg_id, ()),
            (self.LISTING, listing_clocks.Listing("late.lu", ".lu", ("pictures.example",), -HOUR)), {"late.lu"})
        self.assertEqual({"late.rs": (-HOUR, 3), "late.lu": (-HOUR, 0)}, {
            name: (seconds, counts["comparedChannels"]) for name, (seconds, _, counts) in found.items()})

    def test_programmes_that_come_three_times_in_a_row_show_the_error_too(self):
        """Most of Cartoon Network's hours were the same an hour later, and yet all of them stood an hour late."""
        blocks = [title for title in SHOWS for _ in range(3)]
        own, other = guide(count=72, late=1, titles=blocks), guide(count=72, titles=blocks)
        self.assertTrue(guide_lengthening.compare(own, other).same_clock)
        for programmes, moved in ((own, -HOUR), (other, 0)):
            self.assertEqual(moved, listing_clocks.clock_errors(
                dict.fromkeys(("A.rs", "B.rs", "A.(RS).rs", "B.(RS).rs"), "https://pictures.example/logo.png"),
                lambda epg_id: [epg_id.replace(".rs", ".(RS).rs")],
                lambda epg_id: other if "(RS)" in epg_id else programmes, (self.LISTING,))["late.rs"][0])

    def test_what_the_daily_job_found_is_checked_too(self):
        *known, found = listing_clocks.to_check({
            "zee5.com": {"seconds": -HOUR}, ".lu pictures.example": {"seconds": HOUR, "right": ["Man-X.lu"]}})
        self.assertEqual([(listing.name, listing.error) for listing in known], [
            (listing.name, -HOUR if listing.name == "zee5.com" else listing.error) for listing in listing_clocks.WRONG_LISTINGS])
        self.assertTrue(known[1].holds("Zee.News.in", "https://akamaividz.zee5.com/logo.png"))
        self.assertEqual(HOUR, found.error)
        self.assertTrue(found.holds("Man-X.Plus.lu", "https://pictures.example/logo.png"))
        for epg_id, host in (("Man-X.lu", "pictures.example"), ("RTL.lu", "elsewhere.example"), ("RTL.de", "pictures.example")):
            self.assertFalse(found.holds(epg_id, f"https://{host}/logo.png"))

    def test_a_single_channel_that_the_daily_job_found_is_checked_alone(self):
        *_, turkish, austrian = listing_clocks.to_check({
            "TRT.WORLD.HD.tr pictures.example": {"seconds": 3 * HOUR}, "CNN.at": {"seconds": HOUR}})
        self.assertEqual((3 * HOUR, HOUR), (turkish.error, austrian.error))
        self.assertTrue(turkish.holds("TRT.WORLD.HD.tr", "https://pictures.example/logo.png"))
        self.assertTrue(austrian.holds("CNN.at", ""))
        for listing, epg_id, picture in (
            (turkish, "TRT.WORLD.HD.tr", ""), (turkish, "My.TRT.WORLD.HD.tr", "https://pictures.example/logo.png"),
            (austrian, "My.CNN.at", ""), (austrian, "CNN.at", "https://pictures.example/logo.png")):
            self.assertFalse(listing.holds(epg_id, picture))

    def test_such_a_channel_does_not_move_with_its_listing_as_well(self):
        picture = "https://pictures.example/logo.png"
        listings = listing_clocks.to_check({
            ".lu pictures.example": {"seconds": -HOUR}, "RTL.lu pictures.example": {"seconds": HOUR}, "Kanal.3.rs": {"seconds": HOUR}})
        for epg_id, host in (("RTL.lu", picture), ("Kanal.3.rs", ""), ("My.RTL.lu", picture), ("Kanal.33.rs", "")):
            self.assertEqual(1, sum(listing.holds(epg_id, host) for listing in listings), epg_id)

    def test_vietnams_own_titles_prove_its_hour(self):
        """No other listing has its channels, but "Bản tin 9h" is the news of 9 AM there."""
        titles = {"THVL.vn": [(9, "Bản tin 9h"), (18.5, "Thời sự 18h30"), (13, "Phim: Tập 5")],
                  "TN.vn": [(11.5, "Thời sự 11 giờ 30"), (19.75, "Thời sự 19g45")], "HD.vn": [(20, "Phim 20h00: Gió"), (6, "Trạm 6:00")],
                  "DB.vn": [(17, "Xóm 5G"), (18, "Xóm 5G")], "ON.vn": [(12, "Sau 5h"), (15, "Sau 5h")]}

        def moved(late):
            schedules = {epg_id: [(int((hour - 7 + late) * HOUR), 0, title) for hour, title in programmes]
                         for epg_id, programmes in titles.items()}
            return listing_clocks.clock_errors(dict.fromkeys(schedules, ""), lambda _: (), schedules.get)["mytv.com.vn"]

        self.assertEqual((-13 * HOUR, titles.keys(), {"channels": 5, "comparedChannels": 3, "confirmingChannels": 3}), moved(13))
        self.assertEqual((0, titles.keys(), {"channels": 5, "comparedChannels": 3, "confirmingChannels": 0}), moved(0))

    def test_indias_morning_programmes_prove_its_hour(self):
        titles = {"Zee.Salaam.in": [(5.5, "Namaz-E-Fajr"), (20, "Taaza Khabar")],  # the prayer at dawn stood at midnight
                  "Zee.MPCG.in": [(7, "Good Morning MPCG"), (21, "Breakfast News")], "Zee.Cinema.in": [(7, "Sooryavansham")]}

        def found(late):
            schedules = {epg_id: [(int((24 + hour - 5.5 + late) * HOUR), 0, title) for hour, title in programmes]
                         for epg_id, programmes in titles.items()}
            seconds, _, counts = listing_clocks.clock_errors(
                dict.fromkeys(schedules, "https://akamaividz.zee5.com/logo.png"), lambda _: (), schedules.get)["zee5.com"]
            return seconds, counts["comparedChannels"], counts["confirmingChannels"]

        self.assertEqual((11 * HOUR // 2, 2, 2), found(-5.5))
        self.assertEqual((0, 2, 0), found(0))

    def test_the_known_listings_are_told_from_their_neighbours(self):
        serbian, zee, *_ = listing_clocks.WRONG_LISTINGS
        self.assertTrue(serbian.holds("AMC.rs", ""))
        self.assertTrue(serbian.holds("RTS.Nauka.rs", "https://mediasb2c.mts.rs/logo.png"))
        for epg_id in ("AMC.HD.(RS).rs", "RTS.1.HD.rs", "Pink.Movies.rs"):
            self.assertFalse(serbian.holds(epg_id, "https://mediasb2c.mts.rs/logo.png"))
        self.assertTrue(zee.holds("Zee.News.in", "https://akamaividz.zee5.com/logo.png"))
        self.assertFalse(zee.holds("ZEE.NEWS.in", "https://imagesdishtvd2h.whatsonindia.com/logo.png"))


class RepeatedDayTests(unittest.TestCase):
    REAL = guide(first=-20, count=65)

    def test_an_evening_printed_twice_shows_where_the_day_is_wrong(self):
        day = listing_clocks.repeated_day(a_day_late(self.REAL))
        self.assertEqual(day, listing_clocks.RepeatedDay(NOW + 19 * HOUR, NOW + 24 * HOUR))

    def test_a_break_or_a_daily_programme_alone_proves_nothing(self):
        self.assertIsNone(listing_clocks.repeated_day(self.REAL))
        self.assertIsNone(listing_clocks.repeated_day(self.REAL[:20] + self.REAL[38:]))  # nothing printed again
        self.assertIsNone(listing_clocks.repeated_day(a_day_late(self.REAL, again=3)))
        daily = guide(first=-20, count=65, titles=SHOWS[:24])
        self.assertIsNone(listing_clocks.repeated_day(daily[:20] + daily[38:]))

    def late(self, twins, right=()):
        """Five listings that break off; the first ones have a twin elsewhere, ``right`` ones say the days are right."""
        broken = a_day_late(self.REAL)
        schedules = {f"Channel.{n}.no": broken for n in range(5)}
        schedules |= {f"Channel.{n}.dk": broken[21:] if n in right else self.REAL for n in range(twins)}
        found, counts = listing_clocks.late_days(
            [epg_id for epg_id in schedules if epg_id.endswith(".no")],
            lambda epg_id: [epg_id.replace(".no", ".dk")], lambda epg_id: schedules.get(epg_id, ()))
        return sorted(int(epg_id.split(".")[1]) for epg_id in found), counts["no"]

    def test_three_channels_speak_for_the_others_that_broke_off(self):
        self.assertEqual(self.late(twins=3), ([0, 1, 2, 3, 4], {
            "brokenOffChannels": 5, "confirmingChannels": 3, "contradictingChannels": 0, "movedChannels": 5}))

    def test_with_less_proof_only_the_proven_ones_move(self):
        self.assertEqual(self.late(twins=2)[0], [0, 1])
        self.assertEqual(self.late(twins=4, right=(3,))[0], [0, 1, 2])
        self.assertEqual(self.late(twins=0)[0], [])


class LateChannelTests(unittest.TestCase):
    """One website's channels, of which some came out with every day under the date of the next."""
    LATE = frozenset(f"Late.{n}.es" for n in range(5))

    def found(self, lands=("pt", "fr", "sv"), right=(), titles=SHOWS):
        def shown(n, late=0):
            programmes = guide(first=-20, count=65, late=late, titles=[f"{title} {n}" for title in titles])
            return {(start, title) for start, _, title in programmes}
        channels = {f"Late.{n}.es": shown(n, late=24) for n in range(5)}
        channels |= {f"Right.{n}.es": shown(n + 5) for n in range(5)}
        # The first late channels are also shown elsewhere, under other names.
        channels |= {f"Elsewhere.{n}.{land}": shown(n, late=24 * (n in right)) for n, land in enumerate(lands)}
        late, counts = listing_clocks.late_parts(
            channels, {epg_id: "https://pictures.example/1.png" for epg_id in channels if epg_id.endswith(".es")})
        return late, counts

    def test_three_channels_in_three_listings_speak_for_all_late_ones(self):
        self.assertEqual(self.found(), (self.LATE, [{
            "listing": ".es pictures.example", "channels": 5, "confirmingChannels": 3,
            "confirmingListings": 3, "contradictingChannels": 0, "movedChannels": 5}]))

    def test_with_less_proof_nothing_moves(self):
        self.assertEqual(self.found(lands=("pt", "fr")), (frozenset(), []))
        self.assertEqual(self.found(lands=("pt", "fr", "sv", "be"), right=(3,))[0], frozenset())
        # One other listing could be a day early itself.
        late, counts = self.found(lands=("pt", "pt", "pt"))
        self.assertEqual((late, counts[0]["confirmingListings"], counts[0]["movedChannels"]), (frozenset(), 1, 0))

    def test_programmes_that_come_every_day_prove_nothing(self):
        self.assertEqual(self.found(titles=SHOWS[:24]), (frozenset(), []))


class WrongHoursTests(unittest.TestCase):
    """Whole listings that stand at another hour than the same channels everywhere else."""

    def wrong(self, late, daily=()):
        """``late`` has the hours by which each channel of a listing is late: {"lu": {channel number: hours}}."""
        ids = {f"{number}.{listing}": (number, listing, hours)
               for listing, channels in late.items() for number, hours in channels.items()}
        found = listing_clocks.wrong_hours({
            epg_id: listing_clocks.telling_titles((start, title) for start, _, title in guide(
                count=72, late=hours, titles=[f"{show} {number}" for show in SHOWS[:24 if number in daily else None]]))
            for epg_id, (number, _, hours) in ids.items()},
            {epg_id: str(number) for epg_id, (number, _, _) in ids.items()},
            {epg_id: listing for epg_id, (_, listing, _) in ids.items()})
        return {listing: (error.seconds // HOUR, error.confirming, error.compared, error.right) for listing, error in found.items()}

    RIGHT = dict.fromkeys(range(6), 0)

    def test_a_listing_that_all_others_contradict_is_wrong(self):
        others = dict.fromkeys(("de", "fr", "be"), self.RIGHT)
        self.assertEqual({"lu": (-1, 5, 6, ("5.lu",))}, self.wrong({"lu": {**dict.fromkeys(range(5), 1), 5: 0}, **others}))
        self.assertEqual({}, self.wrong({"lu": {0: 1, 1: 1, 2: 1, 3: 0, 4: 0}, **others}))  # several clocks
        self.assertEqual({}, self.wrong({"lu": dict.fromkeys(range(5), 1), "de": self.RIGHT, "fr": self.RIGHT}))  # who is right?
        self.assertEqual({}, self.wrong({"lu": dict.fromkeys(range(2), 1), **others}))

    def test_the_others_are_judged_with_its_times_put_right(self):
        """The Indonesian channels are in three other listings, two of which are wrong themselves."""
        channels = range(10, 13)
        self.assertEqual({"lu": -1, "lt": 2, "id": -13}, {listing: hours for listing, (hours, *_) in self.wrong({
            "de": {**self.RIGHT, **dict.fromkeys(channels, 0)}, "fr": self.RIGHT, "be": self.RIGHT,
            "lu": dict.fromkeys((*range(6), *channels), 1), "lt": dict.fromkeys((*range(6), *channels), -2),
            "id": dict.fromkeys(channels, 13)}).items()})

    def test_the_same_every_day_fits_two_hours(self):
        """13 hours late is 11 hours early there. The channels with other days tell."""
        self.assertEqual({"id": (-13, 6, 6, ())}, self.wrong(
            {"id": dict.fromkeys(range(6), 13), **dict.fromkeys(("de", "fr", "be"), self.RIGHT)}, daily=(0, 1, 2)))


class WrongChannelTests(unittest.TestCase):
    """Single channels at another hour than everywhere else, mostly in listings that are right."""

    WORLD, EUROPE = ("de", "us2", "sg", "fr", "it", "be", "ch", "at"), ("de", "fr", "it", "be", "ch", "at", "nl", "es")
    OTHERS = [title if number % 6 == 0 else f"Something else {number}" for number, title in enumerate(SHOWS)]
    EARLY = ("TRT.World.HD.tr", "pictures.example", "world", -3, SHOWS)

    def wrong(self, *channels, moved=None):
        """``channels`` are (ID, host of its picture, name or None, hours by which it is late, what it shows)."""
        return {name: (error.seconds // HOUR, error.confirming, error.compared) for name, error in listing_clocks.wrong_channels(
            {epg_id: listing_clocks.telling_titles((start, title) for start, _, title in guide(count=72, late=late, titles=titles))
             for epg_id, _, _, late, titles in channels},
            {epg_id: name for epg_id, _, name, *_ in channels if name},
            {epg_id: listing_clocks.listing_of(epg_id, f"https://{host}/logo.png" if host else "") for epg_id, host, *_ in channels},
            moved).items()}

    def abroad(self, *late, name="world", countries=WORLD, titles=SHOWS):
        """The same channel in so many countries."""
        return [(f"World.{country}", "", name, hours, titles) for country, hours in zip(countries, late)]

    def test_five_websites_all_over_the_world_tell_that_a_channel_is_wrong(self):
        self.assertEqual({"TRT.World.HD.tr": (3, 5, 5)}, self.wrong(self.EARLY, *self.abroad(*[0] * 5)))
        self.assertEqual({}, self.wrong(self.EARLY, *self.abroad(*[0] * 4)))
        self.assertEqual({}, self.wrong(self.EARLY, *self.abroad(*[0] * 6, 5, 7)))       # everybody says something else
        self.assertEqual({}, self.wrong(self.EARLY, *self.abroad(*[0] * 6, -3)))         # one has the same hours

    def test_a_country_can_have_other_hours_than_its_neighbours(self):
        """All of Europe had FashionBox three hours earlier than Poland, and both were right."""
        self.assertEqual({}, self.wrong(("FashionBox.HD.pl", "", "world", 3, SHOWS), *self.abroad(*[0] * 8, countries=self.EUROPE)))

    def test_in_its_own_country_two_websites_are_enough(self):
        other = ("Eurosport.1.rs", "elsewhere.example", "world", -3, SHOWS)
        channel = ("Eurosport.1.HD.rs", "", "world", -2, SHOWS)
        for titles in (SHOWS, self.OTHERS):
            self.assertEqual({"Eurosport.1.HD.rs": (-1, 2, 2)}, self.wrong(channel, other, *self.abroad(-3, titles=titles)))
        self.assertEqual({}, self.wrong(channel, other))
        self.assertEqual({}, self.wrong(channel, *self.abroad(-3, -3)))

    def test_they_must_show_much_of_it(self):
        few = ("World.za", "", "world", 0, self.OTHERS)
        self.assertEqual({"TRT.World.HD.tr": (3, 5, 5)}, self.wrong(self.EARLY, *self.abroad(*[0] * 5), few))
        self.assertEqual({}, self.wrong(self.EARLY, *self.abroad(*[0] * 4), few))
        self.assertEqual({}, self.wrong(
            self.EARLY, ("TRT.World.tr", "", "world", 0, self.OTHERS), *self.abroad(0)))

    def test_the_same_again_and_again_fits_many_hours(self):
        early = (*self.EARLY[:4], SHOWS[:12])
        self.assertEqual({}, self.wrong(early, *self.abroad(*[0] * 6, titles=SHOWS[:12])))

    def test_some_minutes_are_no_wrong_hour(self):
        self.assertEqual({}, self.wrong(("World.vn", "", "world", 0.25, SHOWS), *self.abroad(*[0] * 6)))

    def test_a_channel_can_have_other_hours_at_home(self):
        """Seven countries showed Daystar's evening four hours later, and America's stations what its own listing says."""
        channel = ("Daystar.us", "", "world", -4, SHOWS)
        self.assertEqual({"Daystar.us": (4, 7, 7)}, self.wrong(channel, *self.abroad(*[0] * 7)))
        for epg_id, name in (("WYDN-DT.us_locals1", None), ("Daystar.Television.Network.us2", "daystartelevisionnetwork")):
            self.assertEqual({}, self.wrong(channel, *self.abroad(*[0] * 7), (epg_id, "", name, -4, SHOWS)))
            self.assertEqual(1, len(self.wrong(channel, *self.abroad(*[0] * 7), (epg_id, "", name, -3, SHOWS))))

    def test_two_wrong_channels_are_no_proof_for_each_other(self):
        """The BBC's news stood an hour early in Turkey and in Poland, under two names."""
        self.assertEqual({"BBC.News.tr": (1, 6, 6), "BBC.World.News.pl": (1, 6, 6)}, self.wrong(
            ("BBC.News.tr", "", "news", -1, SHOWS), ("BBC.World.News.pl", "", "worldnews", -1, SHOWS),
            *self.abroad(*[0] * 6, name="news"),
            *((f"B.{epg_id}", host, "worldnews", late, titles) for epg_id, host, _, late, titles in self.abroad(*[0] * 6))))

    def test_a_channel_of_a_wrong_listing_can_have_another_error(self):
        """Indonesia's was moved back 13 hours. TRT World came a day early then. Another one could have been right before."""
        moved = {"TRT.World.id": -13 * HOUR}
        for late, error in ((-24, 11), (-13, 0)):
            channel = ("TRT.World.id", "pictures.example", "world", late, SHOWS)
            self.assertEqual({"TRT.World.id": (error, 3, 3)}, self.wrong(channel, *self.abroad(0, 0, 0), moved=moved))
            self.assertEqual({}, self.wrong(channel, *self.abroad(0, 0), moved=moved))
            self.assertEqual({}, self.wrong(channel, *self.abroad(0, 0, 0)))
            self.assertEqual({}, self.wrong((*channel[:3], 0, SHOWS), *self.abroad(0, 0, 0), moved=moved))


class BuilderTests(unittest.TestCase):
    CATALOG = ("Rai.1.HD.it", "Rai.2.it", "Canale.5.it", "Italia.1.it", "Zee.News.in", "ZEE.NEWS.in",
               "Zee.Bangla.HD.in", "ZEE.BANGLA.HD.in")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)
        self.streams = itertools.count(1)

    def schedule(self, channel, programmes, source="epgshare01", picture=""):
        self.db.execute("INSERT INTO channels VALUES(?,?,?,?,?)", (source, channel, channel, channel, picture))
        self.db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
                            [(source, channel, *item, "", "", "[]", 0, "{}") for item in programmes])

    def published(self, channel, source="epgshare01"):
        return self.db.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes WHERE source_key=? AND channel_key=? "
            "ORDER BY start_epoch", (source, channel)).fetchall()

    def rows(self, *channels):
        raws = []
        for name, epg_id, source in channels:
            raw = _mapping_row(server_id="server_2", stream_id=str(next(self.streams)), channel_name=name,
                               category_name="ITALY", epg_id=epg_id, source=source,
                               epg_feed="PANEL" if source == "panel" else "ALL_SOURCES1")
            raw["action"] = "KEEP_PANEL" if source == "panel" else "AUTO_EPGSHARE"
            raws.append(raw)
        return builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)

    def lengthen(self, own):
        self.schedule("Rai1.it", own, "panel:server_2")
        self.schedule("Rai.1.HD.it", guide(count=80))
        rows = self.rows(("IT: Rai 1", "Rai1.it", "panel"), ("IT: Rai 2", "Rai.2.it", "epgshare01"),
                         ("IT: Canale 5", "Canale.5.it", "epgshare01"), ("IT: Italia 1", "Italia.1.it", "epgshare01"))
        counts = builder.lengthen_short_guides(
            rows, self.db, finders=builder.guide_finders(rows, self.CATALOG), now_epoch=NOW)
        return counts, self.published("Rai1.it", "panel:server_2")

    # The guides here begin two hours ago and have a programme every hour.
    FILLED = guide(count=2 + builder.FILLED_GUIDE_SECONDS // HOUR)

    def test_a_short_provider_guide_goes_on(self):
        counts, programmes = self.lengthen(guide(count=14))
        self.assertEqual(programmes, self.FILLED)
        self.assertEqual(counts, {"server_2": {
            "comparedGuides": 1, "lengthenedGuides": 1, "addedProgrammes": len(self.FILLED) - 14}})

    def test_a_provider_guide_by_a_wrong_clock_is_moved_first(self):
        counts, programmes = self.lengthen(guide(count=14, late=1))
        self.assertEqual(programmes, self.FILLED)
        self.assertEqual(counts["server_2"]["correctedClocks"], 1)

    def test_other_programmes_and_long_guides_are_left_alone(self):
        other = guide(count=14, titles=("Boxing", "Chess", "Golf"))
        counts, programmes = self.lengthen(other)
        self.assertEqual((programmes, counts["server_2"]), (other, {"comparedGuides": 1, "differentProgrammes": 1}))

    def test_a_long_provider_guide_keeps_its_end(self):
        counts, programmes = self.lengthen(guide(count=40))
        self.assertEqual((programmes, counts["server_2"]), (guide(count=40), {"comparedGuides": 1}))

    def test_a_short_listing_goes_on_with_the_channels_other_listing(self):
        self.schedule("Zee.News.in", guide(count=14))
        self.schedule("ZEE.NEWS.in", guide(count=80))
        self.schedule("Rai.2.it", guide(count=14))
        rows = self.rows(("IN: Zee News", "Zee.News.in", "epgshare01"), ("IT: Rai 2", "Rai.2.it", "epgshare01"))
        counts = builder.lengthen_short_guides(
            rows, self.db, finders=builder.guide_finders(rows, self.CATALOG), now_epoch=NOW)
        self.assertEqual(self.published("Zee.News.in"), self.FILLED)
        self.assertEqual(self.published("Rai.2.it"), guide(count=14))
        self.assertEqual(counts["server_2"]["lengthenedGuides"], 1)

    def test_a_short_listing_goes_on_with_its_twin_in_another_script(self):
        hindi = ("समाचार", "बहस II", "मौसम")  # a number in Latin letters makes no Latin title
        self.schedule("Zee.News.in", guide(count=14))
        self.schedule("ZEE.NEWS.in", guide(count=80, titles=hindi))
        self.schedule("Zee.Bangla.HD.in", guide(count=14))
        self.schedule("ZEE.BANGLA.HD.in", guide(count=80, late=0.5, titles=hindi))  # other hours, another channel
        rows = self.rows(("IN: Zee News", "Zee.News.in", "epgshare01"),
                         ("IN: Zee Bangla HD", "Zee.Bangla.HD.in", "epgshare01"))
        counts = builder.lengthen_short_guides(
            rows, self.db, finders=builder.guide_finders(rows, self.CATALOG), now_epoch=NOW)
        self.assertEqual([item[:2] for item in self.published("Zee.News.in")], [item[:2] for item in self.FILLED])
        self.assertEqual(self.published("Zee.News.in")[:14], guide(count=14))
        self.assertEqual(self.published("Zee.Bangla.HD.in"), guide(count=14))
        self.assertEqual((counts["server_2"]["otherScripts"], counts["server_2"]["differentProgrammes"]), (1, 1))

    def by_programmes(self, *listings, channel=("NL: Canvas", "Canvas.nl"), also=(), source=None, own=None):
        """A provider's guide, and a source that only this step reads: (rows, counts, the guide's programmes).

        ``also`` names more channels with the same guide.
        """
        from tests.test_same_programmes import xmltv
        self.schedule(channel[1], own or guide(count=14), "panel:server_2")
        rows = self.rows((*channel, "panel"), *((name, channel[1], "panel") for name in also),
                         ("IT: Rai 2", "Rai.2.it", "epgshare01"), ("IT: Canale 5", "Canale.5.it", "epgshare01"),
                         ("IT: Italia 1", "Italia.1.it", "epgshare01"))
        path = Path(self.temp.name) / "source.xml"
        path.write_bytes(source or xmltv(*listings))
        rows, counts = builder.connect_by_programmes(
            rows, self.db, finders=builder.guide_finders(rows, self.CATALOG), source_path=path,
            listings_path=Path(self.temp.name) / "downloads" / "listings.xml", catalog_ids=self.CATALOG,
            window_start=NOW - 3 * 24 * HOUR, now_epoch=NOW)
        self.assertFalse((Path(self.temp.name) / "downloads" / "listings.xml").exists())
        return rows, counts, self.published(channel[1], "panel:server_2")

    def lengthen_by_programmes(self, *listings, **given):
        rows, counts, programmes = self.by_programmes(*listings, **given)
        self.assertEqual(rows[0].effective_source, "panel")
        return counts, programmes

    OTHERS = guide(count=60, titles=SHOWS[::-1])

    def test_a_channel_that_was_sent_another_channels_guide_gets_its_own(self):
        """Rai 1 is on Rai 3, and by its ID and its programmes the guide is Rai 3's."""
        for hours in (14, 60):  # whether the guide ends soon or not
            with self.subTest(hours=hours):
                self.setUp()
                self.schedule("Rai.1.HD.it", self.OTHERS)
                rows, counts, _ = self.by_programmes(
                    ("Rai.3.it", guide(count=80)), channel=("IT: Rai 1", "Rai3.it"), own=guide(count=hours))
                self.assertEqual((rows[0].source_key, rows[0].schedule_channel_key), ("epgshare01", "Rai.1.HD.it"))
                self.assertEqual(counts, {"server_2": {"comparedGuides": 1, "correctedChannels": 1}})
                self.assertEqual(rows[0].metadata_evidence["guideConnection"], {
                    "method": "provider-sends-another-channels", "programmeGate": "CURRENT_OR_UPCOMING_WITHIN_6H",
                    "guideOf": "Rai.3.it", "replacedGuide": "PANEL::Rai3.it"})

    def test_it_keeps_the_guide_while_that_is_not_proven(self):
        for case, channel, listings in (
                ("the guide's ID is the channel's", "Rai1.it", [("Rai.3.it", guide(count=80))]),
                ("nobody else shows these programmes", "Rai3.it", [("Rai.3.it", guide(count=80, late=1))]),
                ("the channel's own name shows them too", "id12.it", [("Rai.1.4K.it", guide(count=80))])):
            with self.subTest(case=case):
                self.setUp()
                self.schedule("Rai.1.HD.it", self.OTHERS)
                rows, _, programmes = self.by_programmes(*listings, channel=("IT: Rai 1", channel))
                self.assertEqual((rows[0].schedule_channel_key, programmes), (channel, guide(count=14)))

    def test_a_guide_shared_with_a_wrong_channel_still_goes_on(self):
        self.schedule("Rai.1.HD.it", self.OTHERS)
        rows, counts, programmes = self.by_programmes(
            ("Rai.3.it", guide(count=80)), channel=("IT: Rai 1", "Rai3.it"), also=("IT: Rai 3",))
        self.assertEqual([row.schedule_channel_key for row in rows[:2]], ["Rai.1.HD.it", "Rai3.it"])
        self.assertEqual(programmes, self.FILLED)
        self.assertEqual((counts["server_2"]["correctedChannels"], counts["server_2"]["lengthenedChannels"]), (1, 1))

    def test_a_guide_goes_on_with_a_listing_under_another_name(self):
        counts, programmes = self.lengthen_by_programmes(
            ("VRT.CANVAS.nl", guide(count=80)), ("Een.nl", guide(count=80, late=1)))
        self.assertEqual(programmes, self.FILLED)
        self.assertEqual(counts, {"server_2": {
            "comparedGuides": 1, "lengthenedGuides": 1, "lengthenedChannels": 1,
            "addedProgrammes": len(self.FILLED) - 14}})
        # What the source says about a programme comes along.
        self.assertEqual(self.db.execute(
            "SELECT description FROM programmes WHERE channel_key='Canvas.nl' ORDER BY start_epoch DESC LIMIT 1"
        ).fetchone(), (f"About {self.FILLED[-1][2]}.",))

    def test_a_listing_with_the_channels_own_name_and_other_programmes_forbids_it(self):
        self.schedule("Rai.1.HD.it", guide(count=80, titles=("Boxing", "Chess", "Golf")))
        counts, programmes = self.lengthen_by_programmes(
            ("La.7.it", guide(count=80)), channel=("IT: Rai 1", "Rai1.it"))
        self.assertEqual(programmes, guide(count=14))
        self.assertEqual(counts, {"server_2": {"comparedGuides": 1, "otherProgrammesUnderOwnName": 1}})

    def test_nothing_is_taken_from_after_a_break_of_half_a_day(self):
        """There the listing may go on with the wrong day."""
        _, programmes = self.lengthen_by_programmes(("VRT.CANVAS.nl", a_day_late(guide(count=80), last=24)))
        self.assertEqual(programmes, guide(count=24))

    def test_a_listing_that_cannot_be_read_leaves_the_guides_alone(self):
        from tests.test_same_programmes import xmltv
        source = xmltv(("VRT.CANVAS.nl", guide(count=80))).replace(b"</desc>", b"</dsc>", 1)
        counts, programmes = self.lengthen_by_programmes(source=source)
        self.assertEqual((counts, programmes), ({}, guide(count=14)))

    def test_a_listing_that_runs_hours_early_is_moved(self):
        for name in ("Zee.News.in", "Zee.Bangla.HD.in"):
            self.schedule(name, guide(late=-5.5, count=40), picture="https://akamaividz.zee5.com/logo.png")
            self.schedule(name.replace("Zee", "ZEE").replace("News", "NEWS").replace("Bangla", "BANGLA"),
                          guide(first=-12, count=60))
        counts = builder.correct_listing_clocks(self.db, self.CATALOG)
        self.assertEqual(counts["zee5.com"], {
            "channels": 2, "comparedChannels": 2, "confirmingChannels": 2, "movedSeconds": 11 * HOUR // 2})
        self.assertEqual(counts["mts.rs"]["movedSeconds"], 0)
        self.assertEqual(self.published("Zee.News.in"), guide(count=40))
        self.assertEqual(self.published("ZEE.NEWS.in"), guide(first=-12, count=60))

    def test_a_listing_that_the_daily_job_found_at_a_wrong_hour_is_moved(self):
        picture = "https://tvmetafiles.example/logo.png"
        self.schedule("Club.RTL.lu", guide(late=1), picture=picture)
        self.schedule("Man-X.lu", guide(), picture=picture)
        for name in ("RTL.lu", "My.RTL.lu"):
            self.schedule(name, guide(late=2), picture="https://elsewhere.example/logo.png")
        self.schedule("RTL.Zwee.lu", guide(late=-3), picture=picture)
        counts = builder.correct_listing_clocks(self.db, self.CATALOG, {
            ".lu tvmetafiles.example": {"seconds": -HOUR, "confirming": 125, "compared": 128, "right": ["Man-X.lu"]},
            "RTL.Zwee.lu tvmetafiles.example": {"seconds": 3 * HOUR, "confirming": 3, "compared": 3},
            "zee5.com": {"seconds": 11 * HOUR // 2, "confirming": 4, "compared": 4},
            "RTL.lu elsewhere.example": {"seconds": -2 * HOUR, "confirming": 6, "compared": 6}})
        for name, seconds in ((".lu tvmetafiles.example", -HOUR), ("RTL.lu elsewhere.example", -2 * HOUR),
                              ("RTL.Zwee.lu tvmetafiles.example", 3 * HOUR)):
            self.assertEqual({"channels": 1, "comparedChannels": 0, "confirmingChannels": 0, "movedSeconds": seconds}, counts[name])
        self.assertEqual([guide(), guide(), guide(), guide(), guide(late=2)], [
            self.published(name) for name in ("Club.RTL.lu", "Man-X.lu", "RTL.Zwee.lu", "RTL.lu", "My.RTL.lu")])

    def test_an_evening_printed_twice_goes_and_the_rest_moves_back_a_day(self):
        real = guide(first=-20, count=65)
        names = ("Rai.1", "Rai.2", "Canale.5", "Italia.1")
        for name in names:
            self.schedule(f"{name}.it", a_day_late(real))
        for name in names[:3]:
            self.schedule(f"{name}.ch", real)
        counts = builder.close_repeated_days(self.db, [f"{name}.{land}" for name in names for land in ("it", "ch")])
        self.assertEqual(counts, {"it": {
            "brokenOffChannels": 4, "confirmingChannels": 3, "contradictingChannels": 0, "movedChannels": 4}})
        for name in names:
            self.assertEqual(self.published(f"{name}.it"), real)

    def test_channels_that_came_out_a_day_late_move_back(self):
        real = guide(first=-20, count=65)
        named = [(number, [f"{title} {number}" for title in SHOWS]) for number in range(5)]
        for number, titles in named:
            late = guide(first=-20, count=65, late=24, titles=titles)
            self.schedule(f"La.{number}.es", late, picture="https://pictures.example/1.png")
            self.schedule(f"Sports_{number}.bein", late)  # has its own correction
        self.schedule("Antena.3.es", real, picture="https://pictures.example/3.png")
        for (_, titles), land in zip(named, ("pt", "fr", "sv")):
            self.schedule(f"Elsewhere.{land}", guide(first=-20, count=65, titles=titles))
        counts, = builder.correct_late_parts(self.db)
        self.assertEqual((counts["confirmingChannels"], counts["movedChannels"]), (3, 5))
        for number, titles in named:
            self.assertEqual(self.published(f"La.{number}.es"), guide(first=-20, count=65, titles=titles))
            self.assertEqual(self.published(f"Sports_{number}.bein"), guide(first=-20, count=65, late=24, titles=titles))
        self.assertEqual(self.published("Antena.3.es"), real)
        self.assertEqual(builder.correct_late_parts(self.db), [])

    def test_only_one_of_two_copies_is_published(self):
        twice = guide(count=6) + [(start + 60, stop + 60, title.upper()) for start, stop, title in guide(count=6)]
        self.schedule("Rai.1.HD.it", twice)
        result = builder.drop_doubled_programmes(self.rows(("IT: Rai 1", "Rai.1.HD.it", "epgshare01")), self.db)
        self.assertEqual(result, {"guides": 1, "droppedProgrammes": 6})
        self.assertEqual(self.published("Rai.1.HD.it"), guide(count=6))

    def test_the_guide_stays_within_what_the_app_can_read(self):
        self.schedule("Rai.1.HD.it", guide(count=80))
        rows = self.rows(("IT: Rai 1", "Rai.1.HD.it", "epgshare01"))
        window = {"window_start": NOW - 2 * HOUR, "window_end": NOW + 72 * HOUR}
        self.assertEqual(builder.app_window_that_fits(rows, self.db, **window), NOW + 72 * HOUR)
        with mock.patch.object(builder, "MAX_APP_PROGRAMMES", 60):
            self.assertEqual(builder.app_window_that_fits(rows, self.db, **window), NOW + 58 * HOUR)
            # The file holds a listing once for every feed it is connected through.
            rows += [dataclasses.replace(rows[0], stream_id="9", epg_feed="IT1")]
            self.assertEqual(builder.app_window_that_fits(rows, self.db, **window), NOW + 28 * HOUR)
        with mock.patch.object(builder, "MAX_APP_PROGRAMMES", 5):  # a day in any case
            self.assertEqual(builder.app_window_that_fits(rows, self.db, **window), NOW + 22 * HOUR)


class ChannelRoleTests(unittest.TestCase):
    def role(self, name, category, stored="radio", **extra):
        raw = _mapping_row(server_id="server_3", stream_id="1", channel_name=name, category_name=category,
                           epg_id="Generic.Dummy.us", source="dummy", epg_feed="DUMMY_CHANNELS")
        return builder.build_metadata({**raw, "channel_role": stored, **extra}, 2).channel_role

    def test_the_rows_own_words_correct_a_stored_radio_guess(self):
        self.assertEqual(self.role("BR - FOX SPORTS 2 UHD", "|AM| BRAZIL"), "linear")
        self.assertEqual(self.role("LAT - PPV 08", "|AM| URUGUAY"), "ppv")
        self.assertEqual(self.role("FR - KIT FM", "|EU| FRANCE"), "radio")
        self.assertEqual(self.role("BR - FOX SPORTS 2 UHD", "|AM| BRAZIL", metadata_locked="TRUE"), "radio")


if __name__ == "__main__":
    unittest.main()
