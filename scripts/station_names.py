"""Local stations by the names viewers know them by.

These are public facts about the channels, so they hold for any provider list.

Canada: the guide source lists the over-the-air stations by call sign
("CJOH-DT.ca2"); providers write the network and the place ("CTV Ottawa").
The places were checked on 25 December 2026 against the stations' own
newscasts in the source: CJOH carries "CTV News Ottawa", CBXFT "Le téléjournal
Alberta". CTV's stations in the Atlantic provinces, TVA's and Noovo's carry no
newscast with a place in its name; those lines rest on the licence alone.

Some stations stand only in the source's list of American stations, because
American viewers near the border receive them too: "CHEK-DT.us_locals1" in
Victoria, "XHCTNL-TDT.us_locals1" (Imagen Televisión) in Monterrey. A call sign
with C is Canadian, one with XE or XH Mexican.

Australia: the source lists the free channels once per city ("7mateSydney.au")
and has no guide without one. Providers often leave the city out ("7 MATE HD").
Sydney and Melbourne share one time zone and, on 25 December 2026, the same
programmes at the same times on every channel but 9Life and 9Rush. A name
without a city therefore means Sydney's guide, except for those two.

Elsewhere the source lists a network once, although viewers get it as one
station per region ("WDR Köln", "Las Estrellas Acapulco"). The stations show the
network's programmes all day except for the local news. Compared on 25 December
2026: two regions of BBC One agree 99 % of the time and ITV1 with Ulster's UTV
96 %, Globo in Rio and São Paulo 89 %; Azteca Uno and Las Estrellas have a feed
for Baja California that is the national one two hours later, to the minute.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from itertools import product

try:
    from scripts import everyday_names
except ImportError:  # run as a script
    import everyday_names

_NEIGHBOUR = re.compile(r"(C[B-KYZ][A-Z]{2,3}|X[EH][A-Z]{1,4})(?:-T?DT)?\.us_locals1$")
_IN_A_CITY = re.compile(r",\.[A-Z]{2}\.us$")

# Network -> the source's name, joined and without "DT" -> places, as written.
_CANADA: Mapping[str, Mapping[str, str]] = {
    "ctv": {
        "cjoh": "ottawa", "cfcf": "montreal", "ckco": "kitchener|kitchener waterloo|kitchener london",
        "ctvhalifax": "atlantic", "ckcw": "moncton", "cklt": "saint john", "cjcb": "sydney|cape breton",
        "cfplachannellondon": "london", "ckprthunderbay": "thunder bay",
        "mctvctvsudburych5": "sudbury|northern ontario", "mctvctvnorthbay": "north bay",
        "mctvctvsaultstemarie": "sault ste marie", "mctvctvtimmins": "timmins", "cfcnl": "lethbridge",
    },
    "ctv 2|ctv two": {
        "ctvtwovancouvervictoria": "vancouver|victoria|vancouver island", "ctvtwolondonwindsor": "london|windsor",
    },
    "global": {
        "chex": "peterborough", "ckws": "kingston", "globalbc": "vancouver|british columbia",
        "globalmanitoba": "winnipeg", "globalokanagan": "kelowna",
        "globalmaritimes": "halifax|atlantic|new brunswick", "globalmaritimescihf": "halifax|atlantic|new brunswick",
    },
    "cbc": {
        "cbat": "new brunswick|fredericton|moncton", "cbct": "charlottetown|pei|prince edward island",
        "cbkt": "regina|saskatchewan", "cbmt": "montreal", "cbmtcbcmontreal": "montreal",
        "cfyk": "yellowknife|north", "cbxt": "edmonton", "cbht": "halifax|nova scotia",
        "cbcstjohns": "newfoundland", "cbctelevisionwindsor9": "windsor",
    },
    "tva": {
        "cftm": "montreal", "cftmmontreal": "montreal", "cfcm": "quebec", "chltsherbrooke": "sherbrooke",
        "chem": "trois rivieres", "cjpm": "saguenay|chicoutimi", "cfer": "rimouski",
        "cimt": "riviere du loup", "chau": "carleton|gaspesie", "chot": "gatineau|hull|ottawa gatineau",
        "cfem": "rouyn noranda|abitibi",
    },
    # Radio-Canada, whose Montreal station is also the national feed.
    "ici tele|ici radio canada tele|radio canada tele|radio canada": {
        "cbft": "|montreal|grand montreal|2", "cbftmontreal": "|montreal|grand montreal|2",  # a list's second copy
        "cbaft": "acadie|moncton|atlantique", "cbxft": "alberta|edmonton",
        "cbuft": "cb yukon|colombie britannique|colombie britannique yukon|vancouver",
        "cjbr": "est quebec|est du quebec|rimouski", "cksh": "estrie|sherbrooke",
        "cktm": "mauricie|mauricie centre du quebec|trois rivieres", "cboft": "ottawa gatineau|ottawa",
        "cbvt": "quebec", "cbkft": "saskatchewan|regina", "cblft": "ontario|toronto",
        "cbwft": "manitoba|winnipeg", "cktv": "saguenay|saguenay lac st jean|saguenay lac saint jean",
    },
    "ici": {"cbuft": "vancouver"},  # "ICI Montréal" can also be the station ICI Télévision
    "noovo|v tele|v": {
        "cfjp": "montreal", "cfap": "quebec", "cfgs": "gatineau", "cfks": "sherbrooke",
        "cfkm": "trois rivieres", "cfrs": "saguenay", "cftf": "riviere du loup",
        "cftfchannel29": "riviere du loup", "cfvs": "val dor|rouyn noranda",
    },
    "city|citytv|city tv": {
        "citytvtoronto": "toronto", "citytvmontreal": "montreal", "citytvvancouver": "vancouver",
        "citytvcalgary": "calgary", "citytvedmonton": "edmonton", "citytvwinnipeg": "winnipeg",
        "citysaskatchewan": "saskatchewan",
    },
    "omni": {"omnivancouver": "bc|british columbia|vancouver", "chnm": "bc|british columbia|vancouver"},
    "chek|chek tv": {"chek": "|victoria|vancouver island"},
    "tele quebec": {"civm": "|montreal"},
}
# "CTV Ottawa Ontario", "CBC Regina SK": each province with its places above.
_PROVINCES: Mapping[str, str] = {
    "ontario|on": "barrie|kingston|kitchener|london|north bay|ottawa|peterborough|sault ste marie|sudbury|"
                  "thunder bay|timmins|toronto|windsor",
    "quebec|qc": "chicoutimi|gatineau|hull|montreal|rimouski|riviere du loup|rouyn noranda|saguenay|sherbrooke|"
                 "trois rivieres|val dor",
    "new brunswick|nb": "fredericton|moncton|saint john", "nova scotia|ns": "halifax|sydney",
    "prince edward island|pei|pe": "charlottetown", "manitoba|mb": "winnipeg", "saskatchewan|sk": "regina|saskatoon",
    "alberta|ab": "calgary|edmonton|lethbridge", "british columbia|bc": "kelowna|vancouver|victoria",
    "northwest territories|nt": "yellowknife",
}
# Channels with one feed that the source lists under a name nobody else writes.
_CANADA_CHANNELS: Mapping[str, str] = {
    "accessiblemediainc": "ami|ami tv", "amitele": "ami tele fr",
    "assembleenationalecfcabletv": "assemblee nationale|assemblee nationale quebec|assemblee nationale du quebec",
    "canalseriesplus": "series plus", "cbcnewsnetwork": "cbc news|cbc newsworld",
    "cablepublicaffairschannel": "cpac en", "cablepublicaffairschannelfrench": "cpac fr",
    "cpaccablepublicaffairschannel": "cpac en", "cpacfcablepublicaffairschannelfrench": "cpac fr",
    "chnu": "joytv|joytv 10|joytv 10 british columbia", "ciit": "faith tv",
    # The Movie Network became Crave in 2018.
    **{f"crave{at}": f"tmn {at}|the movie network {at}|crave {at} tmn {at}" for at in range(1, 5)},
    "ctvnature": "ctv nature discovery science", "ctvnewschannel": "ctv news network|ctv newsnet",
    "eentertainmenttelevisioncanada": "e|e entertainment",
    "fairchildtoronto": "fairchild tv|fairchild television",
    "fairchildvancouvervchild": "fairchild tv pacific|fairchild television pacific",
    "gameshownetwork": "gsn", "hbocanada1": "hbo|hbo canada", "investigationdiscovery": "id",
    "ktla": "ktla los angeles|ktla 5 los angeles", "lecanalnouvellestva": "lcn|lcn fr",
    "magnolianetwork": "diy|diy network|diy network magnolia", "meteomediamm": "meteo|meteo media",
    "msnbccanadacaribbeanandinternational": "msnbc", "ontariolegislature": "ont parl|ontario parliament",
    "prise2": "prise", "savoirmedia": "canal savoir", "telelatinonetwork": "tln|telelatino",
    "temoin": "moi et cie|temoin moi et cie", "tpluse": "travel and escape|travel plus escape|t plus e travel escape",
    "tsc": "shopping|shopping channel|the shopping channel", "tvo": "tv ontario|tv ontario cica",
    "wpchcable": "peachtree|peachtree tv|peach tree|peach tree tv",  # as Canada's cable calls Atlanta's WPCH
    "wpix": "cw 11|cw pix 11|cw pix 11 nyc|pix 11|wpix 11|wpix 11 new york",
    "ytv": "youth television", "ytvp": "ytv pacific",
    # The Montreal station of that name, not Radio-Canada's ICI Télé.
    "icitele": "ici tv|ici tv montreal|ici television|ici television montreal",
}
# The source's name without the city -> how viewers write it, older names included:
# ABC ME became ABC Entertains and ABC TV Plus ABC Family in 2024, 10 Shake
# became Nickelodeon in 2023.
_AUSTRALIA: Mapping[str, str] = {
    "7": "7|seven|channel 7|channel seven", "9": "9|nine|channel 9|channel nine",
    "10": "10|ten|channel 10|channel ten|network 10",
    "7two": "7 two|seven two", "7mate": "7 mate|seven mate", "7flix": "7 flix|seven flix",
    "9gem": "9 gem|nine gem|gem", "9go": "9 go|nine go", "9life": "9 life|nine life", "9rush": "9 rush|nine rush",
    "10bold": "10 bold|ten bold|bold|10 bold drama|10 drama", "10peach": "10 peach|ten peach|peach|10 peach comedy|10 comedy",
    "nickelodeon": "nickelodeon|10 shake|ten shake",
    "abc": "abc|abc tv|abc 1", "abcnews": "abc news|abc news 24|abc 24", "abckids": "abc kids",
    "abcentertains": "abc entertains|abc me", "abcfamily": "abc family|abc tv plus|abc plus",
    "sbs": "sbs|sbs one|sbs 1", "sbsviceland": "sbs viceland", "sbsfood": "sbs food|sbs food network",
    "sbsworldmovies": "sbs world movies", "sbsworldwatch": "sbs world watch", "nitv": "nitv|sbs nitv",
}
_CITIES: Mapping[str, str] = {  # Canberra has Sydney's time and its channels
    "sydney": "sydney|canberra", "melbourne": "melbourne", "brisbane": "brisbane", "adelaide": "adelaide",
    "perth": "perth", "hobart": "hobart",
}
_CITY_DECIDES = frozenset({"9life", "9rush"})
_AUSTRALIA_CHANNELS: Mapping[str, str] = {
    "bloombergtelevision": "bloomberg|bloomberg australia",
    "skythoroughbredcentral": "thoroughbred central|sky racing thoroughbred central",
    "tvsn": "tvsn shopping",
}
# Country, networks (the source's name -> as viewers write it), their regions.
# Stations with programmes of their own are left out, and places whose clock
# differs from the network's, unless the source has the feed they get.
_MEXICO = (
    "acapulco|aguascalientes|altamira|campeche|cdmx|celaya|chilpancingo|chimalhuacan|ciudad de mexico|"
    "ciudad victoria|coatzacoalcos|colima|cordoba|cuernavaca|durango|ecatepec|guadalajara|irapuato|ixtapaluca|"
    "leon|manzanillo|matamoros|melchor ocampo|merida|metro|mexico|monclova|monterrey|morelia|nuevo laredo|oaxaca|"
    "orizaba|pachuca|piedras negras|poza rica|puebla|puerto vallarta|queretaro|reynosa|saltillo|san juan del rio|"
    "san luis potosi|tampico|tapachula|tehuacan|tlaxcala|toluca|torreon|tulancingo|tuxtla gutierrez|uruapan|"
    "veracruz|victoria|villahermosa|xalapa|zacatecas|zapopan"
)
_BAJA_CALIFORNIA = "ensenada|mexicali|tecate|tijuana"
_LATER_IN_BAJA_CALIFORNIA = frozenset(
    ("azteca uno|azteca 1|tv azteca uno|azteca 7|azteca siete|tv azteca 7|las estrellas|canal de las estrellas|"
     "canal once|once tv|nu9ve|nueve|canal nueve|imagen tv|imagen television").split("|"))
_REGIONS: Sequence[tuple[str, Mapping[str, str], str]] = (
    ("uk", {"itv1": "itv|itv 1"},
     "anglia|border|border scotland|carlton|central|central west|channel|channel islands|cymru wales|granada|"
     "london|meridian|meridian south|tyne tees|wales|west|west country|yorkshire|yorkshire west"),
    ("uk", {"channel4": "channel 4"},
     "london|midlands|midlands and west|north|northern ireland|scotland|south|south and east|wales"),
    ("de", {"wdr": "wdr|wdr fernsehen"},
     "aachen|bielefeld|bonn|dortmund|duisburg|dusseldorf|essen|koln|munster|siegen|wuppertal"),
    ("de", {"ndr": "ndr|ndr fernsehen|ndr fs"},
     "hamburg|mecklenburg vorpommern|niedersachsen|schleswig holstein|hh|mv|nds|sh"),
    ("de", {"mdr": "mdr|mdr fernsehen"}, "sachsen|sachsen anhalt|thuringen"),
    ("de", {"rbb": "rbb|rbb fernsehen", "br": "br|br fernsehen"}, "berlin|brandenburg|nord|sud"),
    ("de", {"rtl": "rtl", "sat1": "sat 1"},
     "bayern|bremen and niedersachsen|hamburg and schleswig holstein|hessen|niedersachsen and bremen|nord|"
     "nordrhein westfalen|nrw|rhein neckar|rheinland pfalz|rheinland pfalz and hessen|west"),
    ("fr", {"france3": "france 3"},
     "alpes|alsace|aquitaine|auvergne|bourgogne|bretagne|centre|champagne ardenne|cote d azur|franche comte|"
     "grand est|hauts de france|ile de france|languedoc roussillon|limousin|lorraine|midi pyrenees|"
     "nord pas de calais|normandie|nouvelle aquitaine|occitanie|paris|paris ile de france|pays de la loire|"
     "picardie|poitou charentes|provence alpes|rhone alpes"),
    ("at", {"orf2": "orf 2"},
     "burgenland|karnten|niederosterreich|oberosterreich|salzburg|steiermark|tirol|vorarlberg|wien|"
     "b|k|n|o|s|st|t|v|w"),
    ("it", {"rai3": "rai 3"},
     "abruzzo|basilicata|calabria|campania|emilia romagna|friuli venezia giulia|lazio|liguria|lombardia|marche|"
     "molise|piemonte|puglia|sardegna|sicilia|toscana|umbria|valle d aosta|veneto"),
    ("no", {"nrk1norway": "nrk1"},
     "buskerud|finnmark|hordaland|innlandet|midtnytt|more og romsdal|nordland|nordnytt|rogaland|sogn og fjordane|"
     "sorlandet|telemark|troms|troms og finnmark|trondelag|vestfold|vestfold og telemark|vestland|vestlandsrevyen|"
     "ostfold|ostlandet|ostlandssendingen"),
    ("se", {"svt1": "svt 1"},
     "blekinge|dalarna|gavleborg|halland|helsingborg|jamtland|jonkoping|norrbotten|orebro|ost|skane|smaland|"
     "sodertalje|sormland|stockholm|uppsala|varmland|vast|vasterbotten|vasternorrland|vastmanland"),
    ("br", {"saopaulospglobo": "globo|globo tv|tv globo|rede globo"},
     "sp|sao paulo|eptv|eptv campinas|eptv ribeirao preto|eptv sao carlos|campinas|tem bauru|tem sorocaba|"
     "tribuna santos|vanguarda"),
    ("br", {"globo": "globo|globo tv|tv globo|rede globo"},
     "bahia|belo horizonte|brasilia|cabugi|curitiba|df|florianopolis|fortaleza|inter tv|inter tv cabugi|minas|"
     "minas gerais|natal|nordeste|nsc|nsc tv|nsc florianopolis|porto alegre|rbs|rbs tv|rbs tv pelotas|"
     "rbs porto alegre|rbs tv porto alegre|recife|rio|rio de janeiro|rj|rpc|rpc tv|rpc curitiba|salvador|"
     "verdes mares|verdes mares fortaleza"),
    # Record's and Band's other stations have hours of programmes of their own.
    ("br", {"saopaulosprecord": "record|record tv|rede record", "saopaulospband": "band|band tv"}, "sp|sao paulo"),
    ("mx", {"canalaztecauno": "azteca uno|azteca 1|tv azteca uno",
            "azteca7xhlatnuevolaredomx": "azteca 7|azteca siete|tv azteca 7",
            "canal2demexicocanallasestrellasxew": "las estrellas|canal de las estrellas"}, _MEXICO),
    ("mx", {"canalaztecauno2horas": "azteca uno|azteca 1|tv azteca uno",
            "canaldelasestrellas2horasmexicoxew": "las estrellas|canal de las estrellas"},
     _BAJA_CALIFORNIA + "|2 horas|2hr"),
    ("mx", {"canaltvunam": "tv unam"}, _MEXICO + "|nogales"),  # one live programme for the whole country
    # Every transmitter repeats these from Mexico City. Places with another clock
    # stay out: the source has Canal Once in Tijuana an hour later.
    ("mx", {"canal11demexico": "canal once|once tv", "canal14demexico": "canal catorce|canal 14",
            "canal22demexico": "canal 22", "adnnoticia": "adn 40|adn noticias", "canalforotv": "n plus foro|foro tv"},
     _MEXICO),
    ("mx", {"canal9demexicoxeqtdt": "nu9ve|nueve|canal nueve", "elnu9ve": "nu9ve|nueve|canal nueve"}, _MEXICO),
    ("mx", {"xhtjb": "canal once|once tv", "xewt": "canal 12 de tijuana"}, "tijuana"),
    # Multimedios makes its own news and shows in each city. The one called Plus shows Mexico City's.
    ("mx", {"canal6cdmx": "canal 6|multimedios", "canalmultimediosplus": "canal 6|multimedios",
            "multimediosplus": "canal 6|multimedios"},
     "cdmx|chimalhuacan|ciudad de mexico|ecatepec|ixtapaluca|melchor ocampo|metro"),
    ("mx", {"xewt": "canal 12 de tijuana"}, "|ensenada"),
    # Imagen Televisión stands only among the stations that American viewers receive.
    # Monterrey and Reynosa have the same programmes at the same moment, Tijuana and
    # Mexicali two hours later.
    ("mx", {"xhctnl": "imagen tv|imagen television"}, _MEXICO),
    ("mx", {"xhctti": "imagen tv|imagen television"}, _BAJA_CALIFORNIA),
)
# France 3's regions as the source lists them, and what lists make of them: "F3 HNORMANDIE".
_FRANCE_3: Mapping[str, str] = {
    "alpes": "alpes", "alsace": "alsace", "aquitaine": "aquitaine", "auvergne": "auvergne",
    "bassenormandie": "basse normandie|b normandie", "bourgogne": "bourgogne", "bretagne": "bretagne",
    "centre": "centre", "champagneardenne": "champagne ardenne|champ ardenne", "corseviastella": "corse via stella",
    "viastella": "corse via stella|via stella", "cotedazur": "cote d azur", "franchecomte": "franche comte",
    "hautenormandie": "haute normandie|h normandie", "languedoc": "languedoc|languedoc rou|languedoc roussillon",
    "limousin": "limousin", "lorraine": "lorraine",
    "midipyrenees": "midi pyrenees", "nordpasdecalais": "nord pas de calais|nord pdc",
    "parisiledefrance": "paris ile de france|paris idf", "paysdeloire": "pays de loire|pays de la loire",
    "picardie": "picardie", "poitoucharentes": "poitou charentes|poitou char",
    "provencealpes": "provence alpes|prov alpes", "rhonealpes": "rhone alpes",
}
_CINESTAR: Mapping[str, str] = {  # by the names that they had before there was a second one
    "cinestartv1": "cinestar tv", "cinestartvpremiere1": "cinestar tv premiere|cinestar premiere",
    "cinestartvcomedyandfamily": "cinestar tv comedy|cinestar comedy",
}
_SPORT_KLUB: Mapping[str, str] = {f"sportklub{n}": f"sk {n}" for n in "123456"}
_CHANNELS: Mapping[str, Mapping[str, str]] = {
    "fr": {
        **{f"france3{listed}": "|".join(f"{network} {name}" for network in ("f3", "fr3") for name in names.split("|"))
           for listed, names in _FRANCE_3.items()},
        "tcmcinema": "tcm", "13emerue": "13 rue", "ocs": "cine plus ocs",
        "lcpanps": "lcp public senat|lcp ps", "lcp": "lcp public senat|lcp ps",  # two channels that share one place
    },
    "uk": {
        "itv1": "itv", "stvcentral": "stv central west|stv west|stv glasgow|stv edinburgh",
        "stvnorth": "stv aberdeen|stv dundee|stv grampian",
        # The programmes made in Cambridge and Oxford ended in 2022.
        "bbconeeasthd": "bbc one cambridge", "bbconesth": "bbc one oxford",
        "bbconeyandl": "bbc one yk li|bbc one yorkshire and lincolnshire|bbc one yorks and lincs|bbc one hull",
        "hummasala": "hum news",  # took over the place of Hum Masala on 7 January 2026
        "humeurope": "hum tv|hum tv uk|hum tv europe", "channel4": "c4", "channel5": "5", "5": "5|channel 5",
        "skycinemascifiandhorror": "sky cinema sci fi|sky cinema scifi|sky cinema sci fi horror|sky cinema scifi horror",
        "talkradiotalktv": "talktv|talk tv|talk", "talk": "talktv|talk tv",
    },
    "de": {
        "swrsr": "sr|sr fernsehen|swr saarland",  # Saarland's edition, not that of Stuttgart or Mainz
        "swrbadenwurttemberg": "swr|swr fernsehen", "brfernsehensud": "br|br fernsehen|bayerisches fernsehen",
        "one": "one", "prosiebenmaxx": "pro7 maxx", "folxmusictelevision": "folx|folx tv", "rtlzwei": "rtl 2|rtl ii",
    },
    "us": {
        "metvnetwork": "metv", "roartv": "roar|tbd", "worldchannel": "world",  # TBD became Roar in 2025
        "telemundosatellitefeed": "telemundo", "telemundosatellitefeedpacific": "telemundo west",
        "univisionnetwork": "univision", "univisionnetworkpacific": "univision west",
        "galavisioncablenetwork": "galavision|latin galavision",
        "galavisioncablenetworkpacific": "galavision west|latin galavision west",
        "universo": "nbc universo", "univisiontlnovelas": "univision tlnovelas|univision telenovelas",
        "tudn": "univision deportes",  # until 2019
    },
    "mx": {
        "azteca7xhlatnuevolaredomx": "azteca 7|azteca siete|tv azteca 7", "canal11demexico": "canal once|once tv",
        "canal14demexico": "canal catorce", "canal22demexico": "canal 22", "adnnoticia": "adn 40|adn noticias",
        "canalforotv": "n plus foro", "xhctnl": "imagen tv|imagen television",
        "canal9demexicoxeqtdt": "nu9ve|nueve|el nu9ve|canal nueve", "elnu9ve": "nu9ve|nueve|canal nueve",
        "canalaplus": "a mas|azteca a mas", "aplus": "a mas|azteca a mas",
        "canaltvaztecamundo": "azteca mundo", "tvaztecamundo": "azteca mundo",
    },
    "pl": {
        "tvp3gorzowwielkopolski": "tvp 3 gorzow|tvp 3 gorzow wlkp",
        # By the names they have now, and two by their former ones.
        "polsatsport": "polsat sport 1", "polsatsportextra": "polsat sport 2", "polsatsportnews": "polsat sport 3",
        "polsatjimjam": "jimjam|jim jam",
        **{f"tvp3{city}": f"tvp {city}" for city in (  # until 2013 and again in lists
            "bialystok bydgoszcz gdansk katowice kielce krakow lodz lublin olsztyn opole poznan rzeszow szczecin "
            "warszawa wroclaw").split()},
        "wpolscepl": "wpolsce24", "canalpluskuchnia": "kuchnia plus", "canalplusdomo": "domo plus",
        "tvrepublika": "tele republika|telewizja republika", "polsatviasathistory": "viasat history",
        "polsatviasatexplore": "viasat explore", "polsatviasatnature": "viasat nature",
    },
    "be": {
        "playfictie": "play 5", "playactie": "play 6", "playreality": "play 7", "play": "play 4",  # until 2025
        "vtm2": "q2", "vtm3": "vitaya", "vtm4": "caz",  # until 2020
        "brffernsehen": "brf tv", **{f"voosportworld{n}": f"voo sport {n}|voosport {n}" for n in "123"},
    },
    "at": {
        "pro7maxx": "pro7 max|pro7 max austria", "kabel1doku": "kabel doku|kabel doku austria", "orfsport": "orf sport plus",
        "one": "one", "skysportaustria1": "sky sport austria", "rtlzwei": "rtl 2|rtl ii",
    },
    "ch": {
        "one": "one", "rtlzwei": "rtl 2|rtl ii", "7plusnickelodeon": "7 plus", "7plusnickch": "7 plus",  # one channel, Nickelodeon by day
        "sat1": "sat 1 schweiz", "prosieben": "prosieben schweiz|pro7 schweiz", "canalalphane": "canal alpha",
    },
    "nl": {"l1tv": "l1|l1mburg|l1mburg tv"},
    "dk": {"tvmidtvest": "tv2 midtvest", "tvsyd": "tv2 syd", "kosmopol": "tv2 kosmopol|tv2 lorry"},
    "es": {
        "laligatvhypermotion": "laliga 123|laliga smartbank", "tvgeuropa": "television de galicia europa",
        "esport3": "esport 3 catalunya", "la1": "tve 1|tve la 1", "33": "33|el 33|canal 33",
    },
    "pt": {
        "newsnow": "now", "tracebrasil": "trace brazuca",
        # Numbered until 2019
        "tvcinetop": "tvcine 1|tv cine 1", "tvcineedition": "tvcine 2|tv cine 2",
        "tvcineemotion": "tvcine 3|tv cine 3", "tvcineaction": "tvcine 4|tv cine 4",
    },
    "br": {
        "rbstvportoalegre": "rbs tv", "timesexclusivocnbc": "times brasil|times brasil cnbc|cnbc brasil",
        "tracebrasil": "trace brazuca",
    },
    "ar": {"ciudadmagazine": "magazine|magazine tv|canal magazine", "quiero": "quiero musica|quiero musica en mi idioma",
           "argentinisimasatelital": "argentinisima", "tn": "todo noticias"},
    "pe": {"liga1max": "l1 max"},
    "ec": {"canaltctelevision": "tc|tc tv", "canalgamavision": "gama|gama tv"},
    "uy": {"canal12": "la tele canal 12|teledoce", "canal10": "saeta|saeta canal 10"},
    "pa": {"canal2depanamatvn2": "tvn"},
    "gt": {
        "canal7televisiete": "canal 7|televisiete", "canal11teleonce": "canal 11|teleonce",
        "canal13trecevision": "canal 13|trecevision",
    },
    "cr": {"canal7decostaricateletica": "teletica 7",
           **{f"canal{n}decostarica": f"repretel {n}|repretel canal {n}" for n in ("4", "6", "11")}},
    "do": {
        "canal7deantenalatina": "antena latina|antena 7|antena latina 7", "canal9decolorvision": "color vision|canal 9",
        "canal29deteleuniverso": "teleuniverso|canal 29", "canal37derepublicadominicanacdn": "cdn 37",
        "canal15digitalquincetelemicro": "digital 15|canal 15", "canaltelesistema11": "telesistema",
        "telesistema11": "telesistema",
    },
    "it": {
        "iris": "iris mediaset", "cine34": "cine 34 mediaset", "tgcom": "tgcom 24|mediaset tgcom 24",
        "dmax": "sky dmax", "realtime": "sky real time", "acisporttv": "aci sport|sky aci sport tv",
        "20mediaset": "20|mediaset 20", "20": "20|20 mediaset|mediaset 20",
    },
    "jm": {  # Jamaica's listing has the editions that all English-speaking islands get
        "espncaribbean": "espn|espn1|espn 1", "espn2caribbean": "espn2|espn 2", "betcaribbean": "bet",
        "televisionjamaica": "tvj", "tvjsports": "tvj sports network", "cvmtelevisionlimited": "cvm|cvm tv|cvmtv",
        "hypetvjamaica": "hype tv|hypetv", "pbcjamaica": "pbc", "cnc3": "cnc3 trinidad", "ccntv6": "tv6|tv6 trinidad",
        "calaclassics": "cala classic", "calawesterns": "cala western",
    },
    "bb": {"cbc": "cbc barbados", "rushsports": "rush", "rushprime": "rush sports prime"},
    # Listed by nothing but a number or a word that many channels have: "3HD.th", "360.tr", "Plus.cy".
    "cy": {"plus": "plus cyprus|plus tv|plus tv cyprus"},
    "th": {"3": "channel 3|ch 3|ch3", "7": "channel 7|ch 7|ch7", "one": "one 31|one31|gmm one|gmm one 31"},
    "tr": {"360": "360|360 tv|tv 360", "24tv": "24 tv|kanal 24"},
    "cz": {"ctd": "decko|ct decko"},
    "sk": {"jednotka": "stv 1|rtvs 1|stvr 1", "dvojka": "stv 2|rtvs 2|stvr 2", "24": "rtvs 24|stvr 24"},
    "hu": {"spektrumhome": "spektrum otthon"},
    "ro": {"mtveurope": "mtv|mtv romania", "mtveuro": "mtv|mtv romania"},
    "gr": {"ant1": "antenna|antenna tv", **{f"cosmotesport{n}": f"ote sport {n}" for n in "123456789"}},
    "rs": {
        **_CINESTAR, **_SPORT_KLUB, "n1": "n1 srbija", "b92": "tv b92",
        "redtvpink2": "pink 2", "vestipink3info": "pink 3|pink 3 info",
    },
    "hr": {**_CINESTAR, **_SPORT_KLUB, "n1": "n1 hrvatska", "mrezazg": "mreza tv|mreza"},
    "ba": {**_SPORT_KLUB, "n1": "n1 bih", "bn": "bn tv|tv bn|rtv bn", "tvsarajevo": "tvsa|tv sa"},
    "si": {
        **_SPORT_KLUB, **{f"slo{n}": f"tv slovenija {n}|rtv slovenija {n}" for n in "123"},
        "tvveseljakgolica": "golica|golica tv|tv golica|veseljak tv|tv veseljak",
    },
    "mk": {"тв24": "24 vesti"},
    "al": {"rtv21": "tv 21", "tvdukagjini": "rtv dukagjini", "tvbesa": "rtv besa", "peacetv": "peace tv albania"},
    "in": {  # News channels of one language whose names don't say it
        "tv5kannada": "tv5 news kannada|tv5 kannada news",
        "twentyfournews": "24 malayalam|24 news malayalam|24 malayalam news|news 24 malayalam|news malayalam 24",
    },
    "bg": {  # In Cyrillic letters, and two by the names they had until 2018
        "бнт1": "bnt 1", "бнт2": "bnt 2", "бнт": "bnt 3", "бнтсвят": "bnt 4|bnt world",
        "българияонеър": "bulgaria on air|bg on air|bon air", "еврокомнктв": "evrokom|evrokom tv|eurocom",
        "btvstory": "btv lady",
    },
}
# The source's own name for these is another channel's name: "ICI.Tele.ca2" is
# Montréal's ICI Télévision, "CNN.International.ae" carries France 24, and
# "HUM.Masala.uk" Hum News. An Arab list's Sky News is Sky News Arabia, while
# "Sky.News.ae" is Britain's.
_MISLEADING: Mapping[str, frozenset[str]] = {
    "ca": frozenset({"icitele"}), "ae": frozenset({"cnninternational", "skynews"}), "uk": frozenset({"hummasala"}),
    "il": frozenset({"ערוץ24בשידורחי"}),  # Spain's TVE
    "bg": frozenset({"евроком"}),  # Evrokom once more, with rounded hours; the one called НКТВ has them to the minute
    "jp": frozenset({"tbs1"}),  # the network TBS, not the pay channel "TBS Channel 1"
    "cn": frozenset({"cctv"}),  # "CCTV-8K.cn", and a plain "CCTV" is none of its channels
}


# Listings with another channel's programmes, in both sources, as the channels' own pages at elcinema.com and the same
# channel in HD showed on 2 January 2027.
_SHOWS_ANOTHER = frozenset({
    "時代劇専門チャンネル.jp", "日本映画専門チャンネル.jp",  # period dramas and Japanese films, each has the other's
    "Al.Hayah.Mosalsalat.ae",  # Nile Drama's
    "Cima.ae", "Mix.bel.Araby.TV.ae",  # the same Egyptian films, while Cima had others and Mix bel Araby series
})


def _names_by_id() -> dict[str, dict[str, tuple[tuple[str, ...], ...]]]:
    found: dict[str, dict[str, list[str]]] = {
        "ca": {listed: names.split("|") for listed, names in _CANADA_CHANNELS.items()},
        "au": {listed: names.split("|") for listed, names in _AUSTRALIA_CHANNELS.items()},
    }
    province_of = {place: provinces for provinces, places in _PROVINCES.items() for place in places.split("|")}
    for networks, stations in _CANADA.items():
        for listed, places in stations.items():
            found["ca"].setdefault(listed, []).extend(
                f"{network} {place} {province}" for network in networks.split("|") for place in places.split("|")
                for province in ("", *province_of.get(place, "").split("|")))
    for listed, names in _AUSTRALIA.items():
        for city, places in _CITIES.items():
            without = [""] if city == "sydney" and listed not in _CITY_DECIDES else []
            found["au"].setdefault(listed + city, []).extend(
                f"{name} {place}" for name in names.split("|") for place in (*places.split("|"), *without))
    for market, stations in _CHANNELS.items():
        for listed, names in stations.items():
            found.setdefault(market, {}).setdefault(listed, []).extend(names.split("|"))
    for market, channels in everyday_names.by_listing().items():
        for listed, names in channels.items():
            found.setdefault(market, {}).setdefault(listed, []).extend(names)
    for market, networks, regions in _REGIONS:
        for listed, names in networks.items():
            stations = found.setdefault(market, {})
            for name, region in product(names.split("|"), regions.split("|")):
                for place in dict.fromkeys((region, region.replace(" and ", " und "))):
                    stations.setdefault(listed, []).append(f"{name} {place}")
                    stations.setdefault(listed + "plus1", []).extend(
                        (f"{name} {place} plus 1", f"{name} plus 1 {place}"))
    return {
        market: {listed: tuple(_as_read(name) for name in names) for listed, names in stations.items()}
        for market, stations in found.items()
    }


def _as_read(name: str) -> tuple[str, ...]:
    """The words that `provider_list_profile` makes of a name: east is the rule."""
    return tuple("pacific" if word == "west" else word for word in name.split() if word != "east")


_NAMES = _names_by_id()
# Where "SS.Football.za" is SuperSport Football. Anywhere else "SS" is rather Sky Sports.
_SUPERSPORT = frozenset({"za", "ng", "ke", "gh"})


def on_another_clock(words: Sequence[str]) -> bool:
    """Whether the place at the end gets the network later than Mexico City: "Azteca 7 (Tijuana)", "Nu9ve (Mexicali)"."""
    return words[-1] in _BAJA_CALIFORNIA.split("|") and " ".join(words[:-1]) in _LATER_IN_BAJA_CALIFORNIA


def _listed(words: Sequence[str]) -> str:
    return "".join(word for word in words if word != "dt")


def across_the_border(epg_id: str) -> tuple[str, str] | None:
    """("ca", "chek") for "CHEK-DT.us_locals1", a neighbour's station in the list of American ones."""
    found = _NEIGHBOUR.match(epg_id)
    return (("ca" if found[1].startswith("C") else "mx"), found[1].casefold()) if found else None


def in_a_city(epg_id: str) -> bool:
    """Whether a listing is a network's station, named after its city and state: "CBS.Columbia,.SC.us"."""
    return bool(_IN_A_CITY.search(epg_id))


def other_names(market: str, words: Sequence[str]) -> tuple[tuple[str, ...], ...]:
    """What viewers call the channel that the country's source lists under ``words``."""
    found = _NAMES.get(market, {}).get(_listed(words), ())
    return (*found, ("supersport", *words[1:])) if market in _SUPERSPORT and tuple(words[:1]) == ("ss",) else found


def without_province(market: str, words: Sequence[str]) -> tuple[str, ...]:
    """"CTV Calgary" for "CTV Calgary Alberta"; () for a name that ends in no Canadian province, or in the wrong one."""
    if market != "ca":
        return ()
    for provinces, places in _PROVINCES.items():
        for end in (tuple(name.split()) for name in provinces.split("|")):
            name = tuple(words[:-len(end)])
            if len(name) > 1 and tuple(words[-len(end):]) == end:
                elsewhere = {place for others in _PROVINCES.values() if others != places for place in others.split("|")}
                return () if {name[-1], " ".join(name[-2:])} & elsewhere else name  # "CTV Ottawa Quebec"
    return ()


def shows_another(epg_id: str) -> bool:
    """Whether a listing was seen with another channel's programmes."""
    return epg_id in _SHOWS_ANOTHER


def misleading(market: str, words: Sequence[str]) -> bool:
    """Whether the source lists this channel under another channel's name."""
    return _listed(words) in _MISLEADING.get(market, ())
