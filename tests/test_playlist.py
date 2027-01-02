import gzip
import json
import unittest

from scripts import playlist


def m3u(*entries):
    """(what stands behind #EXTINF:, address) as a playlist."""
    return "#EXTM3U\n" + "".join(f"#EXTINF:{told}\n{address}\n" for told, address in entries)


ADDRESS = "http://provider.invalid:8080/someone/secret/{}"


class PlaylistTests(unittest.TestCase):
    def read(self, text, **more):
        return playlist.read(text.encode() if isinstance(text, str) else text, **more)

    def names(self, text):
        return [(channel.name, channel.category) for channel in self.read(text).channels]

    def one(self, told, address=ADDRESS.format(7)):
        channel, = self.read(m3u((told, address))).channels
        return channel

    def test_a_usual_entry(self):
        self.assertEqual(self.one('-1 tvg-id="DAVE.uk" tvg-name="UK: Dave" tvg-chno="12" group-title="UK | ENT",UK: Dave HD'),
                         ("7", "UK: Dave HD", "UK | ENT", "DAVE.uk", "12", "", ""))

    def test_names_with_commas_and_quotes(self):
        self.assertEqual(self.one('-1 group-title="Films",Lock, Stock TV').name, "Lock, Stock TV")
        self.assertEqual(self.one('-1 tvg-name="UK: "Dave" HD" group-title="UK",UK: "Dave", HD')[1:3], ('UK: "Dave", HD', "UK"))
        self.assertEqual(self.one('-1 group-title="Say "hi"", "Hi" TV')[1:3], ('"Hi" TV', 'Say "hi"'))

    def test_odd_ways_to_write_attributes(self):
        for told in ("-1 group-title='News' tvg-id=a.uk,A = B TV", "0,group-title=\"News\" tvg-id=\"a.uk\",A = B TV",
                     "-1 GROUP-TITLE=\"News\" tvg_id=\"a.uk\" , A = B TV", "-1.5 group-title=News tvg-id=a.uk,A = B TV"):
            with self.subTest(told):
                self.assertEqual(self.one(told)[1:4], ("A = B TV", "News", "a.uk"))
        self.assertEqual(self.one("-1,A = B TV").name, "A = B TV")
        self.assertEqual(self.one('-1 tvg-name="Only here" group-title="X",').name, "Only here")
        self.assertEqual(self.one('-1 group-title="A &amp; B",Tom &amp; Jerry')[1:3], ("Tom & Jerry", "A & B"))

    def test_attributes_whose_writing_went_wrong(self):
        for told in (
                '-1 tvg-id=“a.uk” group-title=“UK | News”,BBC One', '-1 tvg-id=""a.uk"" group-title=""UK | News"",BBC One',
                '-1 tvg-id=\\"a.uk\\" group-title=\\"UK | News\\",BBC One', '-1 tvg-id="a.uk group-title="UK | News",BBC One',
                '-1 tvg-id="a.uk" group-title="UK | News,BBC One', '-1,BBC One tvg-id="a.uk" group-title="UK | News"',
                '-1 tvg-id="a.uk" group-title="UK | News" BBC One', '-1;tvg-id="a.uk";group-title="UK | News";BBC One',
                '-1 tvg-id="a.uk" group-title="UK | News",,BBC One', '-1 tvg-id=&quot;a.uk&quot; group-title=&quot;UK | News&quot;,BBC One',
                '-1 tvg-id="a.uk" tvg-logo="data:image/png;base64,iVBO/w0=" group-title="UK | News",BBC One'):
            with self.subTest(told):
                self.assertEqual(self.one(told)[1:4], ("BBC One", "UK | News", "a.uk"))
        self.assertEqual(self.one("-1 BBC One").name, "BBC One")
        self.assertEqual(self.read("#EXTM3U\n#EXTINF : -1 , BBC One\nhttp://a.invalid\n").channels[0].name, "BBC One")

    def test_texts_as_people_read_them(self):
        for told, name in (("-1,Sky%20Sports%20F1", "Sky Sports F1"), ("-1,%D0%9A%D0%B8%D0%BD%D0%BE", "Кино"), ("-1,100% Hits", "100% Hits"),
                           ("-1,Tom &amp;amp; Jerry", "Tom & Jerry"), ("-1,\u00a0One\u2028 Two ", "One Two"), ('-1 tvg-name="x",null', None)):
            with self.subTest(told):
                if name:
                    self.assertEqual(self.one(told).name, name)
                else:
                    self.assertRaises(playlist.PlaylistError, self.one, told)
        self.assertEqual(self.one('-1 tvg-id="null" group-title="None",One')[2:4], ("", ""))
        self.assertEqual(len(self.one("-1," + "A" * 30_000).name), playlist.LONGEST_NAME)

    def test_lines_that_ran_into_each_other_or_broke(self):
        wanted = [("One", "UK"), ("Two HD", "UK")]
        for text in (
                '#EXTM3U #EXTINF:-1 group-title="UK",One http://a.invalid/1 #EXTINF:-1 group-title="UK",Two HD http://a.invalid/2',
                '#EXTM3U\n#EXTINF:-1 group-title="UK",Onehttp://a.invalid/1#EXTINF:-1 group-title="UK",Two HD\nhttp://a.invalid/2',
                '#EXTM3U\n#EXTINF:-1 group-title="UK",\nOne\nhttp://a.invalid/1\n#EXTINF:-1 group-title="UK",Two\nHD\nhttp://a.invalid/2',
                '#EXTM3U\n#EXTINF:-1 tvg-name="One\n" group-title="UK",One\nhttp://a.invalid/1\n#EXTINF:-1 group-title="UK",Two HD\nremoved\n',
                '<html><pre>#EXTM3U<br>\n#EXTINF:-1 group-title="UK",One<br>\nhttp://a.invalid/1<br>\n#EXTINF:-1 group-title="UK",Two HD<br/>\n</pre>',
                '"#EXTM3U"\n"#EXTINF:-1 group-title=""UK"",One"\nhttp://a.invalid/1\n"#EXTINF:-1 group-title=""UK"",Two HD"\nhttp://a.invalid/2'):
            with self.subTest(text):
                self.assertEqual(self.names(text), wanted)

    def test_a_folder_that_is_named_once_for_all_its_channels(self):
        entries = [("-1 group-title=\"A\",A1", "x://"), *[(f"-1,A{number}", "x://") for number in (2, 3, 4)],
                   ("-1 group-title=\"B\",B1", "x://"), *[(f"-1,B{number}", "x://") for number in (2, 3, 4)]]
        self.assertEqual([folder for _, folder in self.names(m3u(*entries))], [*"AAAABBBB"])
        entries.append(("-1 group-title=\"B\",B5", "x://"))  # named again where nothing changes
        self.assertEqual([folder for _, folder in self.names(m3u(*entries, entries[-1]))], ["A", "", "", "", "B", "", "", "", "B", "B"])

    def test_the_folder_can_stand_on_a_line_of_its_own(self):
        text = "#EXTM3U\n#EXTINF:0,One\n#EXTGRP:News\n#EXTVLCOPT:x=y\nhttp://a.invalid/1\n#EXTINF:0,Two\nhttp://a.invalid/2\n"
        self.assertEqual(self.names(text), [("One", "News"), ("Two", "")])

    def test_movies_and_shows_are_left_out(self):
        found = self.read(m3u(
            ("-1,One", ADDRESS.format(1)), ("-1,Film", "http://p.invalid/movie/a/b/2.mkv"),
            ("-1,Show", "http://p.invalid/series/a/b/3"), ('-1 tvg-type="movies",Film', ADDRESS.format(4)),
            ("-1,Film", "http://p.invalid/files/film.mp4?x=1")))
        self.assertEqual([channel.name for channel in found.channels], ["One"])
        self.assertEqual(found.left_out, {"a movie or show": 4})

    def test_only_the_number_comes_from_an_address(self):
        for address, number in ((ADDRESS.format("123.ts"), "123"), ("http://p.invalid/live/a/b/5.m3u8|User-Agent=x", "5"),
                                ("http://p.invalid/play.php?mac=0&stream=991&extension=ts", "991")):
            self.assertEqual(self.one("-1,One", address).stream_id, number)
        # Here the last part could be the password.
        for address in ("http://p.invalid/12345/67890", "http://p.invalid/a/b/67890/", "http://p.invalid/hls/one.m3u8", "http://[bad/a/b/1"):
            self.assertRegex(self.one("-1,One", address).stream_id, r"^p[0-9a-f]{20}$")
        self.assertEqual(self.one("-1,One", "http://p.invalid/a").stream_id, self.one("-1,One", "http://q.invalid/b").stream_id)

    def test_every_stream_has_its_own_id(self):
        found = self.read(m3u(
            ("-1,One", ADDRESS.format(1)), ("-1,One", ADDRESS.format(1)), ("-1,Two", "http://other.invalid/a/b/1"),
            ("-1,Three", "http://a.invalid"), ("-1,Three", "http://b.invalid")))
        self.assertEqual([channel.name for channel in found.channels], ["One", "Two", "Three", "Three"])
        self.assertEqual(len({channel.stream_id for channel in found.channels}), 4)
        self.assertEqual(found.left_out, {"the same stream again": 1})

    def test_a_list_without_addresses_still_names_its_channels(self):
        self.assertEqual(self.names("#EXTM3U\n#EXTINF:-1 group-title=\"A\",One\n#EXTINF:-1,Two\n"), [("One", "A"), ("Two", "")])

    def test_broken_lines_cost_only_themselves(self):
        found = self.read("#EXTM3U\n#EXTINF\nhttp://a.invalid\nhttp://a.invalid/x\n#EXTINF:-1,One\nhttp://a.invalid/y\n")
        self.assertEqual([channel.name for channel in found.channels], ["One"])
        self.assertEqual(found.left_out, {"without a name": 1, "an address without a name": 1})

    def test_encodings(self):
        text = '#EXTM3U\r\n#EXTINF:-1 group-title="España",Fútbol\r\nhttp://a.invalid\r\n'
        wanted = [("Fútbol", "España")]
        for content in (text.encode(), text.encode("utf-8-sig"), text.encode("utf-16"), text.encode("cp1252"),
                        gzip.compress(text.encode()), text.replace("\r\n", "\r").encode()):
            self.assertEqual([channel[1:3] for channel in self.read(content).channels], wanted)
        mixed = text.encode("cp1252") + "#EXTINF:-1,Канал\nhttp://b.invalid\n".encode()
        self.assertEqual([channel.name for channel in self.read(mixed).channels], ["Fútbol", "Канал"])

    def test_xtream_answers(self):
        streams = [{"num": 3, "name": "UK: Dave", "stream_type": "live", "stream_id": 70, "category_id": "9", "epg_channel_id": "Dave.uk"},
                   {"name": "A film", "stream_type": "movie", "stream_id": 71}, {"name": None, "stream_id": 72}, "no record",
                   {"name": "Solo", "stream_id": "73", "category_id": None, "epg_channel_id": None}]
        folders = [{"category_id": "9", "category_name": "UK | ENT", "parent_id": 0}]
        wanted = (("70", "UK: Dave", "UK | ENT", "Dave.uk", "3", "9", ""), ("73", "Solo", "", "", "", "", ""))
        for answer in (streams, dict(enumerate(streams))):
            found = self.read(json.dumps(answer), categories=json.dumps(folders).encode())
            self.assertEqual(found.channels, wanted)
            self.assertEqual(found.left_out, {"a movie or show": 1, "without a name": 1})

    def test_answers_that_broke_off_or_have_something_in_front(self):
        streams = json.dumps([{"name": "UK: Dave", "stream_id": 70}, {"name": "UK: Gold", "stream_id": 71}])
        both = [("70", "UK: Dave"), ("71", "UK: Gold")]
        for text, wanted in (
                (streams[:-20], both[:1]), ("<br />\n<b>Warning</b>:  foreach() in <b>/x.php</b><br />\n" + streams, both),
                (streams.replace("UK: Dave", "UK: Da\\xve"), [("70", "UK: Da\\xve"), both[1]]), (streams.replace("UK: ", "UK:\t"), both),
                ("\n".join(json.dumps(one) for one in json.loads(streams)), both), ('{"0": ' + streams[1:-1].replace("}, {", '}, "1": {'), both)):
            with self.subTest(text):
                self.assertEqual([channel[:2] for channel in self.read(text).channels], wanted)
        for odd in ("abc/../x", "=cmd()", "1" * 5000, True, [1]):
            channel, = self.read(json.dumps([{"name": "One", "stream_id": odd}])).channels
            self.assertRegex(channel.stream_id, "^p[0-9a-f]{20}$")

    def test_other_answers(self):
        live = {"name": "Dave", "stream_type": "live", "stream_id": 70, "category_id": "9"}
        for answer, folders, left_out in (
                ({"user_info": {"username": "secret"}, "categories": {"live": [{"category_id": "9", "category_name": "UK"}]},
                  "available_channels": {"70": live, "71": {**live, "stream_type": "movie"}}}, None, {"a movie or show": 1}),
                ({"js": {"total_items": 1, "data": [{"id": "70", "name": "Dave", "tv_genre_id": "9", "cmd": "x"}]}},
                 {"js": [{"id": "9", "title": "UK", "alias": "uk"}]}, {}),
                ({"UK": [live], "Movies": [live]}, None, {"a movie or show": 1}),
                ([{"name": "UK", "channels": [{"title": "Dave", "url": ADDRESS.format(70)}]}], None, {})):
            with self.subTest(answer):
                found = self.read(json.dumps(answer), categories=json.dumps(folders).encode() if folders else None)
                self.assertEqual([channel[:3] for channel in found.channels], [("70", "Dave", "UK")])
                self.assertEqual(found.left_out, left_out)
        self.assertEqual(self.names('["One", "Two"]'), [("One", ""), ("Two", "")])

    def test_tables_without_a_heading_that_we_know(self):
        wanted = [("One", "UK"), ("Two", "UK"), ("Three", "FR")]
        for text in (
                "1,One,UK\n2,Two,UK\n3,Three,FR\n", "sep=;\nname;group\nOne;UK\nTwo;UK\nThree;FR\n", "Kanal\tGruppe\nOne\tUK\nTwo\tUK\nThree\tFR\n",
                "UK,#genre#\nOne,http://a.invalid/1\nTwo,http://a.invalid/2\nFR,#genre#\nThree,http://a.invalid/3\n",
                'name,group\n"One",UK\n"Two,UK\n,\n"Two","UK"\nThree,FR\n'):
            with self.subTest(text):
                found = [found for found in self.names(text) if found[0] != "Two,UK"]  # a quote that nobody closed
                self.assertEqual(found, wanted)
        self.assertEqual(self.names("One\nTwo\nThree\n"), [("One", ""), ("Two", ""), ("Three", "")])

    def test_players_and_receivers(self):
        wanted = [("One", "", "1"), ("Two", "", "2")]
        for text in (
                "[playlist]\nFile1=http://a.invalid/live/a/b/1.ts\nTitle1=One\nLength1=-1\nFile2=http://a.invalid/live/a/b/2.ts\nTitle2=Two\n",
                '<?xml version="1.0" encoding="ISO-8859-1"?><playlist xmlns="http://xspf.org/ns/0/"><trackList><track><title>One</title><location>http://a.invalid/live/a/b/1.ts'
                "</location></track><track><location>http://a.invalid/live/a/b/2.ts</location><title>Two</title></track></trackList></playlist>"):
            self.assertEqual([(channel.name, channel.category, channel.stream_id) for channel in self.read(text).channels], wanted)
        service = "#SERVICE 4097:0:1:0:0:0:0:0:0:0:http%3a//a.invalid/live/a/b/{}.ts:{}\n#DESCRIPTION {}\n"
        text = ("#NAME list\n#SERVICE 1:64:0:0:0:0:0:0:0:0::--- UK ---\n#DESCRIPTION --- UK ---\n"
                + service.format(1, "One", "One") + service.format(2, "Two", "Two HD"))
        self.assertEqual([channel[:3] for channel in self.read(text).channels], [("1", "One", "UK"), ("2", "Two HD", "UK")])

    def test_the_country_as_an_attribute(self):
        self.assertEqual(self.one('-1 tvg-country="AL" group-title="News",One').country, "AL")

    def test_tables(self):
        for text in ("Name,Group,tvg-id\nDave HD,UK,Dave.uk\n", "stream id;Channel name;category name;TVG-ID\n;Dave HD;UK;Dave.uk\n",
                     "channel_name\tcategory\ttvg_id\nDave HD\tUK\tDave.uk\n"):
            with self.subTest(text):
                channel, = self.read(text).channels
                self.assertEqual(channel[1:4], ("Dave HD", "UK", "Dave.uk"))

    def test_what_is_no_list_is_refused_without_repeating_it(self):
        for content in (b"", b"[]", b"#EXTM3U\n", b"{broken", b"<html>secret</html>", b"a,b\n1,2\n", b"\x1f\x8bdamaged",
                        b"[" * 100_000, b'{"user_info": {"username": "secret"}}', b'<tv><channel id="secret"/></tv>',
                        b"#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXTINF:9.009,\nhttp://a.invalid/secret.ts\n", bytes(range(32)) * 99):
            with self.subTest(content), self.assertRaises(playlist.PlaylistError) as caught:
                self.read(content)
            self.assertNotIn("secret", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
