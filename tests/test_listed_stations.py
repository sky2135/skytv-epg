from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import listed_stations

LISTED = (
    "CW.KTVL-DT2.Medford.OR.us", "CBS.KTVL.Medford.OR.us", "MyNet.KMYU.KUTVDT2.Salt.Lake.City.UT.us",
    "NBC.WNBC.New.York.NY.us", "NBC.WNBC-DT2.New.York.NY.us", "FOX.KTVUDT.San.Francisco.CA.us",
    "ABC.KECY-DT2.Yuma.AZ.us", "Fox.5.Plus.WDCA.Washington.DC.us", "PBS.KIDS.KUHT-DT3.Houston.TX.us",
    "CW.Salem.IN.us", "CBS.KTVL.Medford.OR.ca",
)


class ListedStationTests(unittest.TestCase):
    stations = listed_stations.ListedStations.of(LISTED)

    def named(self, name):
        return self.stations.named(name)

    def test_the_network_on_a_side_channel(self):
        self.assertEqual(self.named("US CW 10 (KTVL) Medford"), ("CW.KTVL-DT2.Medford.OR.us",))
        self.assertEqual(self.named("US CBS 10 (KTVL) Medford"), ("CBS.KTVL.Medford.OR.us",))
        self.assertEqual(self.named("US ABC 10 (KTVL) Medford"), ())  # it doesn't carry that

    def test_a_listing_that_names_two_stations(self):
        for name in ("US My Network (KMYU) Salt Lake City", "US MyNet (KUTV-DT2) Salt Lake City"):
            with self.subTest(name=name):
                self.assertEqual(self.named(name), ("MyNet.KMYU.KUTVDT2.Salt.Lake.City.UT.us",))

    def test_the_main_channel_unless_the_row_says_another(self):
        self.assertEqual(self.named("US NBC 4 (WNBC) New York"), ("NBC.WNBC.New.York.NY.us",))
        self.assertEqual(self.named("US NBC (WNBC-DT2) New York"), ("NBC.WNBC-DT2.New.York.NY.us",))

    def test_by_its_network_and_city(self):
        self.assertEqual(self.named("US: FOX 2 SAN FRANCISCO"), ("FOX.KTVUDT.San.Francisco.CA.us",))

    def test_other_services_of_a_station_and_names_without_one(self):
        for name in ("US Fox 5 Plus (WDCA)", "US PBS Kids (KUHT) Houston", "US CW Salem", "US History"):
            with self.subTest(name=name):
                self.assertEqual(self.named(name), ())


if __name__ == "__main__":
    unittest.main()
