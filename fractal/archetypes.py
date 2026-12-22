from collections import defaultdict
from bisect import insort
from logging import warning
from statistics import median, quantiles, pstdev
from time import time

from .config import SharedConfig, HOT_WINDOW, SIMILAR_DECKS_CUTOFF, MONEY_CARD_COUNT, MONEY_CARD_PRICE_CUTOFF, RISING_CARDS_CUTOFF_PCT, MAT_DIFF_CARD_LIMIT, MAIN_DIFF_CARD_LIMIT, SIDE_DIFF_CARD_LIMIT, RISING_CARD_LIMIT
from .shared import lineage, SPIRIT_ONLY
from .stats import ElementStats, ChampStats
from .cards import BANLIST, REMOVED_FROM_PRXY
from .datalayer import get_card_img, pricedb

SUBTYPES = {}

class Archetype:
    def __init__(self, name, require_cards, exclude_cards=[],
                require_types={}, require_combos=[],
                require_element=None, shortname=None):
        self.name = name
        self.require = require_cards
        self.exclude = exclude_cards
        self.require_types = require_types
        self.require_combos = require_combos
        if shortname is not None:
            self.shortname = shortname
        else:
            self.shortname = name
        self.require_element = require_element
        self.earliest = None
        self.subtypes = []
        self.champ_subtypes = {}
        self.el_subtypes = {}
        self.subtype_of = None

        self.matched_decks = []

    def match(self, deck):
        """
        To be called on a Deck instance that has already
        had deck.els populated by find_elements().
        Returns True if the deck matches this archetype and False otherwise.
        """
        if self.require_element and self.require_element not in deck.els:
            return False
        found_cards = 0
        for cardname in deck:
            if cardname in self.exclude:
                return False

            if cardname in self.require:
                # Keep looking in case an exclude card comes later
                found_cards += 1

        for t,tcount in self.require_types.items():
            if tcount > 0:
                if t not in deck.card_types.keys() or deck.card_types[t] < tcount:
                    return False
            if tcount < 0: # negative require_types means it's a maximum
                if t in deck.card_types.keys() and deck.card_types[t] > abs(tcount):
                    return False

        if self.require_combos:
            combo_found = False
            for combo in self.require_combos:
                combopieces_found = []
                for cardname in deck:
                    if cardname in combo and cardname not in combopieces_found:
                        combopieces_found.append(cardname)
                        if len(combopieces_found) == len(combo):
                            combo_found = True
                            break
                if combo_found:
                    break
            if not combo_found:
                return False

        if found_cards:
            self.add_match(deck)
            return True

        return False

    def add_match(self, deck):
        if not SharedConfig.go_fast and not self.subtype_of:
            for d in self.matched_decks:
                sim = deck.similarity_to(d)
                if sim >= SIMILAR_DECKS_CUTOFF:
                    if d in [d2[0] for d2 in deck.similar_decks]:
                        # Already matched, probably via a different overlapping archetype
                        continue
                    #print(f"Similarity: {sim}% ({deck.entrant} {deck.date} vs {d.entrant} {d.date})")
                    # if (d in [x[1] for x in deck.similar_decks]):
                    #     print(f"Inserting duplicate similar_deck?? {d} vs {deck}")
                    #     exit(1)
                    insort(deck.similar_decks, [d, sim], key=lambda x:x[0].date)
                    #deck.similar_decks.append([d, sim])
                    insort(d.similar_decks, [deck, sim], key=lambda x:x[0].date)
                    #d.similar_decks.append([deck, sim])
        self.matched_decks.append(deck)

        for lineage in deck.lineages:
            if lineage not in self.champ_subtypes.keys():
                self.champ_subtypes[lineage] = Champtype(lineage, self)
            self.champ_subtypes[lineage].matched_decks.append(deck)
        if not deck.lineages:
            if SPIRIT_ONLY not in self.champ_subtypes.keys():
                self.champ_subtypes[SPIRIT_ONLY] = Champtype(SPIRIT_ONLY, self)
            self.champ_subtypes[SPIRIT_ONLY].matched_decks.append(deck)

        for deck_el in deck.els:
            if deck_el not in self.el_subtypes.keys():
                self.el_subtypes[deck_el] = Eltype(deck_el, self)
            self.el_subtypes[deck_el].matched_decks.append(deck)


    def analyze(self):
        self.matched_decks.sort(key=lambda d: d.entrant.evt_time *1000 + 9999-d.entrant.placement, reverse=True)
        if self.matched_decks:
            self.earliest = self.matched_decks[-1].date

        self.elements = ElementStats()
        self.champdata = ChampStats()
        wins = 0
        matches = 0
        for d in self.matched_decks:
            self.elements.add_deck(d)
            self.champdata.add_deck(d)
            wins += d.entrant.wins
            wins += d.entrant.ties/2
            matches += d.entrant.wins+d.entrant.losses+d.entrant.ties

        if matches:
            self.winrate = round(100*wins/matches, 1)
            self.total_matches = matches

        self.analyze_card_freq()
        self.analyze_hot_cards()
        self.analyze_card_stats()
        self.analyze_money_cards()
        self.analyze_affordability()
        if self.subtypes:
            self.subtypes.sort(key=lambda x: len(x.matched_decks), reverse=True)
            for st in self.subtypes:
                st.analyze()

        if self.champ_subtypes:
            sorted_subtypes = [(k,v) for k,v in self.champ_subtypes.items()]
            sorted_subtypes.sort(key=lambda x: len(x[1].matched_decks), reverse=True)
            self.champ_subtypes = {k:v for k,v in sorted_subtypes}
            for ct in self.champ_subtypes.values():
                ct.analyze()

        if self.el_subtypes:
            sorted_subtypes = [(k,v) for k,v in self.el_subtypes.items()]
            sorted_subtypes.sort(key=lambda x: len(x[1].matched_decks), reverse=True)
            self.el_subtypes = {k:v for k,v in sorted_subtypes}
            for et in self.el_subtypes.values():
                et.analyze()

    def calc_card_freq(self, matched_decks):
        card_freqs = {
            "mat": defaultdict(int),
            "main": defaultdict(int),
            "side": defaultdict(int)
        }
        card_etc = defaultdict(None)
        for deck in matched_decks:
            for card_o in deck.mat:
                card_freqs["mat"][card_o["card"]] += 1
            for card_o in deck.main:
                card_freqs["main"][card_o["card"]] += 1
            for card_o in deck.side:
                card_freqs["side"][card_o["card"]] += 1
        total_decks = len(self.matched_decks)
        card_freqs2 = {}
        for cf_type, card_freq in card_freqs.items():
            cf_sorted = list(card_freq.items())
            cf_sorted.sort(key=lambda x:x[1], reverse=True)
            card_freqs2[cf_type] = {
                c: {
                    "card": c,
                    "pct": round(100*f/total_decks, 1),
                    # "quant": f, # cardimg macro would use this instead of pct
                    "img": get_card_img(c),
                    "banned": (True if c in BANLIST else False),
                    "removed": (True if c in REMOVED_FROM_PRXY.keys() else False),
                } for c,f in cf_sorted
            }
        return card_freqs2

    def analyze_card_freq(self):
        self.card_freqs = self.calc_card_freq(self.matched_decks)

    def analyze_hot_cards(self):
        cutoff_time_ms = (int(time()) - HOT_WINDOW) * 1000
        hot_decks  = [d for d in self.matched_decks
                      if d.entrant.evt_time > cutoff_time_ms]
        cold_decks = [d for d in self.matched_decks
                      if d.entrant.evt_time <= cutoff_time_ms]

        card_freqs_hot = self.calc_card_freq(hot_decks)
        card_freqs_cold = self.calc_card_freq(cold_decks)

        cf_merged = []
        for cf_type, card_freq in card_freqs_hot.items():
            if cf_type == "side":
                # Disregard sideboards for now
                continue
            for c,f in card_freq.items():
                if c in card_freqs_cold[cf_type].keys():
                    pct_delta = f["pct"] - card_freqs_cold[cf_type][c]["pct"]
                    # if pct_delta > 0:#TODO:remove
                    #     print(f"Hot Card: {c}\n  before:{card_freqs_cold[cf_type][c]['pct']}\n  now:{f['pct']}\n  delta:{pct_delta}")
                else:
                    # card's % in cold decks is 0
                    pct_delta = f["pct"]
                f["pct"] = pct_delta
            cf_merged += list(card_freq.items())

        cf_merged.sort(key=lambda x:x[1]["pct"], reverse=True)
        self.card_freqs_hot = {k:v for k,v in cf_merged if v["pct"] > RISING_CARDS_CUTOFF_PCT}
        for v in self.card_freqs_hot.values():
            v["pct"] = f"+{v['pct']:.1f}"

    def analyze_card_stats(self):
        total_decks = 0
        total_floating = 0
        total_of_type = defaultdict(int)
        for deck in self.matched_decks:
            total_decks += 1
            total_floating += deck.floating
            for k,v in deck.card_types.items():
                total_of_type[k] += v
        if total_decks == 0:
            warning(f"No decks for archetype {self.name}")
            self.average_floating = 0
            self.average_of_type = {k:0 for k,v in total_of_type.items()}
            return
        self.average_floating = round(total_floating / total_decks, 0)
        total_of_type_sorted = [(k,v) for k,v in total_of_type.items()]
        total_of_type_sorted.sort(key=lambda x:x[1], reverse=True)
        self.average_of_type = {k: round(v / total_decks, 0) for k,v in total_of_type_sorted}

    def analyze_money_cards(self):
        money_cards = []
        for sect,limit in ( ("mat", MAT_DIFF_CARD_LIMIT),
                            ("main", MAIN_DIFF_CARD_LIMIT),
                            ("side", SIDE_DIFF_CARD_LIMIT) ):
            for cardname in list(self.card_freqs[sect].keys())[:limit]:
                price = pricedb.get_card_price(cardname)
                if price:
                    money_cards.append( (cardname, price) )
        money_cards.sort(key=lambda x:x[1], reverse=True)
        self.money_cards = {}
        for cardname,price in money_cards[:MONEY_CARD_COUNT]:
            if price >= MONEY_CARD_PRICE_CUTOFF:
                self.money_cards[cardname] = {
                    "card": cardname,
                    "price": price,
                    "img": get_card_img(cardname)
                }

    def analyze_affordability(self):
        deck_prices = [d.price_num for d in self.matched_decks]
        if not deck_prices:
            self.median_price = 0.0
            #self.budget_heroes = []
            self.price_range = "(No data)"
            return

        self.median_price = round(median(deck_prices), 2)
        # Calculate a "typical" price range as median ± standard deviation
        # with each end clamped to the observed min/max deck price
        std_dev = pstdev(deck_prices)
        min_price = min(deck_prices)
        max_price = max(deck_prices)
        low_bound = max(min_price, self.median_price-std_dev)
        high_bound = min(max_price, self.median_price+std_dev)
        self.price_range = f"${int(low_bound)}–${int(high_bound)}"

        ## The following "Budget Heroes" calculation wasn't that useful.
        ## In the case of Fractals, the standard deviation is rather small.
        # q25 = quantiles(deck_prices)[0]
        # cheap_decks = [d for d in self.matched_decks if d.price_num <= q25]
        # cheap_good_decks = [d for d in cheap_decks if d.entrant.is_high_scoring()]
        # self.budget_heroes = cheap_good_decks

    def load_videos(self):
        videos = []
        for d in self.matched_decks:
            videos += d.videos
        self.videos = []
        for v in videos:
            if v not in self.videos:
                self.videos.append(v)
        self.videos.sort(key=lambda v:v["event"].date, reverse=True)

    def add_subtype(self, *args, **kwargs):
        st = Archetype(*args, **kwargs)
        self.subtypes.append(st)
        st.subtype_of = self
        SUBTYPES[st.name] = st
        return st

class Champtype(Archetype):
    def __init__(self, lineage, parent):
        self.name = lineage
        self.shortname = lineage
        self.earliest = None
        self.subtypes = []
        self.subtype_of = parent
        self.matched_decks = []

        self.champ_subtypes = None
        self.require_element = None
        self.el_subtypes = None

class Eltype(Archetype):
    def __init__(self, el, parent):
        self.name = el
        self.shortname = el
        self.require_element = el
        self.subtypes = []
        self.subtype_of = parent
        self.matched_decks = []
        self.champ_subtypes = None
        self.el_subtypes = None

ARCHETYPES = {}
def add_archetype(*args,**kwargs):
    a = Archetype(*args, **kwargs)
    ARCHETYPES[a.name] = a
    return a

NO_ARCHETYPE  = Archetype(
    "Rogue Decks",
    [],
    shortname=""
)

add_archetype(
    "Rile",
    [
        "Rile the Abyss",
    ]
)

water_allies = add_archetype(
    "Water Allies",
    [
        "Gildas, Chronicler of Aesa",
        "Lurking Assailant",
        "Esteemed Knight",
        "Trained Sharpshooter",
        "Corhazi Trapper",
        "Halocline Scout",
        "Sword Saint of Eventide",
        "Lunete, Frostbinder Priest",
        "Jueying, Shadowmare",
        "Imperial Panzer",
        "Aquifer Seneschal",
        "Vigil Rempart",
        "Sablier Guard",
    ],
    exclude_cards=[
        "Spirit Blade: Ensoul",
        "Dawn of Ashes",
        "Fabled Sapphire Fatestone",
        "Sacrifice Play",
    ],
    require_types={
        "ALLY": 20
    },
    require_element="Water",
    shortname="Allies"
)

water_allies.add_subtype(
    "Water Unique Allies",
    [
        "Jueying, Shadowmare"
    ],
    require_types={
        "UNIQUE": 16
    },
    shortname="Unique"
)

wind_allies = add_archetype(
    "Wind Allies",
    [
        "Gildas, Chronicler of Aesa",
        "Inspiring Call",
        "Woodland Squirrels",
        "Lurking Assailant",
        "Esteemed Knight",
        "Trained Sharpshooter",
        "Vigilant Sentry",
        "Shimmercloak Assassin",
        "Haze Droid",
        "Dilu, Auspicious Charger",
        "Oath of the Sakura",
        "Liu Bei, Oathkeeper",
        "Imperial Panzer",
        "Unrelenting Warden",
        "Chrysalis, Hazy Caterpillar",
        "Banner Knight",
        "Windrider Vanguard",
        "Axis Gale Scholar",
        "Sun Ce, Weaponsmaster",
        "Charged Mannequin",
        "Wicked Gildbreaker",
        "Hulking Rearguard",
    ],
    exclude_cards=[
        "Spirit Blade: Ascension",
        "Dungeon Guide",
        "Shadowstrike",
        "Storm Slime",
        "Wildgrowth Feline",
        "Dawn of Ashes",
        "Seiryuu's Command",
        "Atmos Armor Type-Ares",
    ],
    require_types={
        "ALLY": 22
    },
    require_element="Wind",
    shortname="Allies"
)

wind_allies.add_subtype(
    "Unique Wind Allies",
    [
        "Mortal Ambition",
        "Dilu, Auspicious Charger",
    ],
    shortname="Unique"
)
wind_allies.add_subtype(
    "Robo Wind Allies",
    [
        "Manufacture Cell",
    ],
    shortname="Robo",
)
wind_allies.add_subtype(
    "Balance Wind Allies",
    [
        "Gildas, Chronicler of Aesa"
    ],
    exclude_cards=[
        "Dilu, Auspicious Charger",
    ],
    shortname="Balance",
)

fire_aggro = add_archetype(
    "Fire Aggro",
    [
        "Arthur, Young Heir",
        "Rococo, Explosive Maven",
        "Hone by Fire",
        "Fang of Dragon's Breath",
        "Flamewing Fowl",
        "Heated Vengeance",
        "Rending Flames",
        "Blazing Bowman",
        "Cinder Geyser",
        "Peppered Chef",
        "Vermilion Decree",
        "Molten Echo",
    ],
    require_element="Fire",
    shortname="Aggro",
    exclude_cards=[
        # "Vanitas, Obliviate Schemer",
        "Relentless Outburst",
        "Ghosts of Pendragon",
        "Dungeon Guide",
        "Ashen Riffle", # Suited is its own category for now
        "Straight Flare",
        "Firebloom Flourish", # Separate out Firebloom aggro
        "Fabled Ruby Fatestone", # Try separating out Suzaku decks
        "Aetheric Calibration", # Separate out Aetherwing decks
        "Cinderbloom Tender", # Separate out Cinderbloom combo decks
        "Combustible Potion", #Separate out other Herb Burn decks
        "Erupting Rhapsody", # Separate out Erupting
        "Volcanic Crescendo", # ^^
    ]
)

add_archetype(
    "Herb Burn",
    [
        "Cinderbloom Tender",
        "Combustible Potion",
    ],
    require_combos=[
        [
            "Cinderbloom Tender",
            "Searing Rebuke",
        ],
        [
            "Floral Arrangement",
            "Combustible Potion",
        ],
    ],
    require_element="Fire",
    exclude_cards=[
        "Dungeon Guide",
        "Volcanic Crescendo",
        "Firebloom Flourish",
    ],
    shortname="Burn"
)

add_archetype(
    "Astra Cleric",
    [
        "Cosmic Bolt",
        "Cometfall",
        "Astra Sight",
        "Spellshield: Astra",
        "Astral Seal",
        "Prima Materia",
        "Astromech Attendant",
        "Supernova Divination",
    ],
    exclude_cards=[
        "Diana, Moonpiercer",
    ],
    shortname="Astra",
)

umbra_ranger = add_archetype(
    "Umbra Ranger",
    [
        "Carter, Synthetic Reaper",
        "Mindbreak Bullet",
        "Umbral Tithe",
        "False Step",
        "Gloamspire Wraith",
        "Demon's Aim",
        "Nightmare Coil",
    ],
    exclude_cards=[
        "Ciel, Mirage's Grave",
        "Alice, Phantom Monarch",
        "Tristan, Shadowdancer",
    ],
    shortname="Umbra"
)
umbra_ranger.add_subtype("Cursebreaker",
    [
        "Diana, Cursebreaker",
    ],
    shortname=""
)
umbra_ranger.add_subtype("Duskstalker",
    [
        "Diana, Duskstalker",
    ],
    shortname=""
)

lwa = add_archetype(
    "Luxem Assassin",
    [
        "Lightweaver's Assault",
        "Luxera's Map",
        "Insignia of the Corhazi",
        "Thousand Refractions",
        "Gleaming Cut",
    ],
    exclude_cards=[
        "Guo Jia, Heaven's Favored"
    ],
    shortname="Luxem"
)
lwa.add_subtype(
    "Serene",
    [
        "Spirit of Serene Fire",
        "Spirit of Serene Water",
        "Spirit of Serene Wind",
    ],
    shortname="",
)
lwa.add_subtype(
    "Non-Serene",
    [
        "Lightweaver's Assault",
        "Luxera's Map",
        "Insignia of the Corhazi",
        "Thousand Refractions",
        "Gleaming Cut",
    ],
    exclude_cards=[
        "Spirit of Serene Fire",
        "Spirit of Serene Water",
        "Spirit of Serene Wind",
    ],
    shortname="",
)

erupting = add_archetype(
    "Erupting",
    [
        "Erupting Rhapsody",
        "Volcanic Crescendo",
    ]
)
erupting.add_subtype(
    "Rhapsody",
    ["Erupting Rhapsody"],
    shortname=""
)
erupting.add_subtype(
    "Crescendo",
    ["Volcanic Crescendo"],
    shortname=""
)

add_archetype(
    "Ravishing Mill",
    [
        "Ravishing Finale",
    ],
    require_combos=[
        # Must be able to activate the Nico Bonus to qualify as mill
        [
            "Ravishing Finale",
            "Nico, Whiplash Allure",
        ],
        [
            "Ravishing Finale",
            "Nico, Rapture's Embrace",
        ]
    ],
    shortname="Mill"
)

add_archetype(
    "Penguin Mill",
    [
        "Fractal of Polar Depths",
    ],
    exclude_cards=[
        "Ravishing Finale",
        "Guo Jia, Blessed Scion",
        "Zhang Jiao, Way of Peace", # Try to exclude Fractals decks but include
                                    # Ari mill decks with a couple Burst Asunder
        "Dynastic Whirlpool", # Covered by its own archetype
    ],
    shortname="Mill"
)

add_archetype(
    "Arcane Mage",
    [
        "Rai, Storm Seer",
        "Arcane Blast",
        "Advent of the Stormcaller",
        "Erratic Bolt",
        "Voltaic Sphere",
        "Spellshield: Arcane",
    ],
    exclude_cards=[
        "Baleful Oblation",
        "Guo Jia, Heaven's Favored",
        "Ciel, Mirage's Grave",
        "Lorraine, Blademaster",
        "Lorraine, Honed Operative",
    ],
    shortname="Arcane"
)

add_archetype(
    "Arcane Warrior",
    [
        "Staves X Ultra",
        "Piccarda, Night Rider",
        "Conductive Strike",
        "Rumble Coordinator",
        "Capacitance X Psycho",
    ],
    exclude_cards=[
        "Rai, Archmage",
        "Lorraine, Spirit Ruler",
        "Sabela, Gossamer Penance",
        "Casella, Sky's Cantatrice",
    ],
    shortname="Arcane"
)

add_archetype(
    "Arcane Cleric",
    [
        "Let My Thunder Be Heard",
        "Thunderbolt Oratorio",
        "Voxilis Progression",
        "Sonic Boom, Thunder's Echo",
        "Voxilis Finale Ultimo",
        "Electra, Stormlight Beacon",
        "Final Refrain",
    ],
    exclude_cards=[
        "Rai, Archmage",
        "Lorraine, Wandering Warrior",
    ],
    shortname="Arcane"
)

add_archetype(
    "Slimes",
    [
        "Storm Slime",
        "Ethereal Slime",
    ],
    exclude_cards=[
        "Merlin, Kingslayer"
    ]
)

add_archetype(
    "Slice & Dice",
    [
        "Slice and Dice",
    ],
    exclude_cards=[
        "Shadowstrike",
        "Corhazi Trapper",
        "Lightweaver's Assault",
    ],
    require_types={
        "ACTION": 29
    }
)

crux_lorraine = add_archetype(
    "Crux Lorraine",
    [
        "Ghosts of Pendragon",
        "Spirit Blade: Ascension",
        "Spirit Blade: Dispersion",
        "Spirit Blade: Ensoul",
    ],
    exclude_cards=[
        "Merlin, Kingslayer",
        "Merlin, Brilliant Vestige",
    ],
    shortname="Crux"
)
crux_lorraine.add_subtype(
    "Ensoul",
    ["Spirit Blade: Ensoul"]
)
crux_lorraine.add_subtype(
    "Spirit Ruler",
    ["Lorraine, Spirit Ruler"],
    shortname=""
)
crux_lorraine.add_subtype(
    "Crux Knight",
    ["Lorraine, Crux Knight"],
    shortname=""
)
crux_lorraine.add_subtype(
    "Psycho",
    ["Capacitance X Psycho"],
    require_combos=[
        [
            "Capacitance X Psycho",
            "Numinous Monk",
        ],
    ]
)
crux_lorraine.add_subtype(
    "Vertus",
    ["Vertus, Gaia's Roar"],
    require_combos=[
        [
            "Vertus, Gaia's Roar",
            "Spirit Blade: Retribution",
        ]
    ]
)

crux_mage = add_archetype(
    "Crux Mage",
    [
        "Incarnate Majesty",
        "Ghosts of Pendragon",
    ],
    require_combos=[
        ["Merlin, Kingslayer"]
    ],
    exclude_cards=[
        "Lorraine, Crux Knight",
        "Lorraine, Spirit Ruler",
        "Coruscation",
        "Shattered Hope",
    ],
    shortname="Crux"
)
mage_prismatic = crux_mage.add_subtype(
    "Prismatic Fire Crux",
    [
        "Favorable Winds",
        "Scatter Essence",
        "Repelling Palmblast",
        "Potion Infusion: Seal",
        "Freezing Steel",
        "Chilling Touch",
        "Fracturize",
        "Rising Tides",
        "Refracting Missile",
        "Primordial Ritual",
        "Lost in Thought",
    ],
    require_element="Fire",
    shortname="Prismatic",
)
crux_lorraine.add_subtype(
    "Prismatic Fire Crux",
    mage_prismatic.require, # same set of cards for the lorraine version
    require_element="Fire",
    shortname="Prismatic",
)

crux_hybrid = add_archetype(
    "Crux Hybrid",
    [
        "Merlin, Kingslayer",
        "Lorraine, Spirit Ruler",
        "Lorraine, Crux Knight",
    ],
    require_combos=[
        [
            "Lorraine, Blademaster",
            "Merlin, Memory Thief",
        ]
    ],
    shortname="Crux"
)
crux_hybrid.add_subtype(
    "Prismatic Fire Crux",
    mage_prismatic.require, # same set of cards for hybrid too
    require_element="Fire",
    shortname="Prismatic",
)

add_archetype(
    "Crux Assassin",
    [
        "Spirit Blade: Terminus",
        "Luminous Quartz",
        "Soultrace Tesselation",
    ],
    require_combos=[
        [
            "Merlin, Memorite Vassal",
            "Merlin, Brilliant Vestige",
        ]
    ],
    exclude_cards=[
        "Lorraine, Crux Knight",
        "Lorraine, Spirit Ruler",
    ],
    shortname="Crux Sheen"
)

shadowstrike = add_archetype(
    "Shadowstrike",
    [
        "Shadowstrike",
    ]
)
shadowstrike.add_subtype(
    "Inspiring",
    [
        "Inspiring Call",
    ]
)
shadowstrike.add_subtype(
    "Outlook",
    [
        "Corhazi Outlook"
    ]
)

neosg = add_archetype(
    "Neos Guardian",
    [
        "Atmos Armor Type-Ares",
        "Cordelia, Aurous Kaiser",
        "Summon Sentinels",
        "Assemble the Ancients",
        "Blade of Creation",
        "Smash with Obelisk",
        "Amorphous Strike",
    ],
    exclude_cards=[
        "Beguiling Coup", # Aside: this doesn't even work the way you want it to
        "Beatrice, Program Architect"
    ],
    shortname="Neos"
)

# neosg.add_subtype(
#     "Domains",
#     [
#         "Wayfinder's Map",
#         "The Eternal Kingdom",
#     ],
#     require_types={
#         "DOMAIN": 10
#     },
# )

add_archetype(
    "Neos Tamer",
    [
        "Evil Claw-Calcabrina",
        "Evil Claw-Malacoda",
        "Progenerator Overseer",
        "Programmatica Prime",
        "Singularity Directive",
        "Machine Replicator",
        "Convoking Slime",
        "Protocol/VIRUS",
    ],
    exclude_cards=[
        "Silvie, Slime Sovereign"
    ],
    shortname="Neos"
)
# Note: keep an eye out for Virgilian Prime combo archetypes
# including non-Beatrice versions of the combo

add_archetype(
    "Beast",
    [
        "Geldus, Terror of Dorumegia",
        "Capricious Lynx",
        "Tempest Silverback",
    ],
    exclude_cards=[
        "Fireball",
        "Spirit Blade: Ascension",
        "Storm Slime",
        "Ethereal Slime",
        "Jinzhuo, Bands of Virtue", # Separate Byakko decks
    ]
)

add_archetype(
    "Tera Tamer",
    [
        "Artificer's Opus",
        "Kraal, Stonescale Tyrant",
        "Vertus, Gaia's Roar",
        "Arima, Gaia's Wings",
    ],
    exclude_cards=[
        "Kongming, Fel Eidolon",
        "Diao Chan, Idyll Corsage",
        "Ciel, Mirage's Grave",
        "Alice, Phantom Monarch",
        "Lamentation's Toll", # Sometimes uses Vertus for its power stat
        "Spirit Blade: Retribution", # same as above
    ],
    shortname="Tera"
)

add_archetype(
    "Overlord",
    ["Overlord Mk III"],
    exclude_cards=[
        "Mary Ann, Maladroit Maid",
        "Awaken Ombre",
        "Spectral Haunting"
    ],
    require_types={
        # Try to separate from Wind Robo Allies by defining these as decks with
        # not enough allies to qualify there.
        "ALLY": -21
    },
)

add_archetype(
    "Exia Warrior",
    [
        "Enrage",
        "Relentless Outburst",
        "Exia Sight",
        "Mend Flesh",
        "Proof of Life",
    ],
    exclude_cards=[
        "Dante, Hemomancer",
        "Dynastic Whirlpool",
    ],
    shortname="Exia"
)

add_archetype(
    "Exia Mage",
    [
        "Hemoflux Drain",
        "Rhesus Eradication",
        "Blood Surge",
        "Unruled Bereavement",
        "Thanatotic Hemosynth",
        "Elysian Aspirant",
        "Vascular Collapse",
        "Spellshield: Exia",
    ],
    exclude_cards=[
        "Jin, Zealous Maverick", # use the Lv2 just in case of Weight of Looking Up type shenanigans
        #"Dante, Hematic Overdrive", # Separate out Divine Comedy decks (maybe)
    ],
    shortname="Exia"
)

# Keeping an eye on this as a possible separate archetype:
# add_archetype(
#     "Divine Comedy",
#     [
#         "Dante, Hematic Overdrive",
#     ]
# )

add_archetype(
    "Tera Mage",
    [
        "Leeching Bolt",
        "Yudi, Gossamer Jade",
        "Ruinous Pillars of Qidao",
        "Semiternal Sage",
        "Spellshield: Tera",
        "Conduit of Seasons",
        "Sempiternal Sage",
        "Bagua of Vital Demise",
        "Xukong, Shifted Fates",
    ],
    exclude_cards=[
        "Silvie, With the Pack", # Exclude the Lv2 in case people run the Lv3 to banish with Weight of Looking Up
        "Diao Chan, Dreaming Wish",
    ],
    shortname = "Tera",
)

razorgale = add_archetype(
    "Razorgale",
    [
        "Razorgale Calling",
    ],
)
razorgale.add_subtype(
    "Rainbow Potions",
    [
        "Combustible Potion",
        "Soothing Potion"
    ],
    require_element="Wind",
    shortname="Rainbow"
)
razorgale.add_subtype(
    "Raccoon",
    [
        "Bandit, Gaze Leader"
    ]
)

add_archetype(
    "Cats",
    [
        "Wildgrowth Feline",
        "Tempus Stalker",
    ],
    exclude_cards=[
        # Try not to overlap w/ slimes
        "Ethereal Slime",
        "Storm Slime"
    ]
)

add_archetype(
    "Resonators",
    [
        "Forese, Fervid Cantor"
    ]
)

add_archetype(
    "Fractal",
    [
        "Burst Asunder",
    ],
    require_types={
        "PHANTASIA": 15
    },
    exclude_cards=[
        # "Dungeon Guide",
        "Strategem of Myriad Ice",
        "Firebloom Flourish",
        "Dynastic Whirlpool",
    ]
)
add_archetype(
    "Luxem Tamer",
    [
        "Felicitous Flock",
        "Fatestone of Heaven",
        # "Excalibur, Cleansing Light", # Genbu decks with a couple Excaliburs for Nullifying Lantern shouldn't qualify as a different archetype
        "Glorious Presence",
        # "Sunblessed Gazelle", # Try to split these from Seiryuu decks
    ],
    exclude_cards=[
        "Zander, Blinding Steel",
        "Zander, Corhazi's Chosen",
        "Tonoris, Genesis Aegis",
        "Seiryuu's Command",
    ],
    shortname="Luxem",
)

add_archetype(
    "Seiryuu",
    [
        "Fabled Azurite Fatestone"
    ],
    require_combos=[[
        # Other decks might banish the fatestone from mat deck, but only
        # Guo Jia decks will flip it
        "Guo Jia, Chosen Disciple",
        "Fabled Azurite Fatestone",
    ]],
)
add_archetype(
    "Genbu",
    [
        "Fabled Sapphire Fatestone"
    ]
)
add_archetype(
    "Byakko",
    [
        "Fabled Emerald Fatestone"
    ]
)
suzaku = add_archetype(
    "Suzaku",
    [
        "Fabled Ruby Fatestone"
    ]
)
suzaku.add_subtype(
    "Fatestone Midrange",
    [
        "Lavaplume Fatestone",
    ],
    require_types={
        "ITEM": 10
    },
    exclude_cards=[
        "Peppered Chef",
        "Rococo, Explosive Maven",
    ],
    shortname="Midrange"
)

teradiao = add_archetype(
    "Tera Cleric",
    [
        "Scepter of Awakening",
        "Blossoming Denial",
        "Season's End",
        "Bloom: Winter's Chill",
        "Maiden of Primal Virtue",
    ],
    exclude_cards=[
        "Kongming, Ascetic Vice", # Exclude Lv2s in case people run the Lv3 to banish with Weight of Looking Up
        "Kongming, Erudite Strategist",
        "Silvie, with the Pack",
    ],
    shortname="Tera",
)

add_archetype(
    "Firebloom Burn",
    [
        "Firebloom Flourish",
    ],
    exclude_cards=teradiao.require+[
        "Dungeon Guide"
    ],
    shortname="Burn"
)

add_archetype(
    "Dawn of Ashes",
    [
        "Dawn of Ashes",
    ]
)

add_archetype(
    "Suited",
    [
        "Ashen Riffle",
        "Noire, Ace of Spades",
        "Rouge, Ace of Hearts",
        "Bleu, Ace of Diamonds",
        "Verita, Queen of Hearts",
        "Edelstein, Queen of Diamonds",
        "Senaris, Six of Diamonds",
        "Raised Slash",
    ]
)

add_archetype(
    "Oblation",
    [
        "Baleful Oblation",
    ],
    require_combos=[
        [
            "Baleful Oblation",
            "Advent of the Stormcaller",
        ],
        [
            "Baleful Oblation",
            "Golden Checkmate",
        ],
        [
            "Baleful Oblation",
            "Ionized Asceticism",
        ]
    ]
)

umbra_guardian = add_archetype(
    "Umbra Guardian",
    [
        "Beguiling Coup",
        "Carter, Synthetic Reaper",
        "Extorting Blackjack",
        "Soutirer Vortex",
        "Ombreux Chevalier",
        "Baleful Oblation",
        "Spirelle, Schwartz Queen",
        "Grim Pastiche",
        "Pouvoir Absolu",
        "Nocturne's Oblivion",
        "Sinistre Stab",
        "Abnegation",
    ],
    exclude_cards=[
        "Diana, Duskstalker",
        "Diana, Cursebreaker",
        "Alice, Phantom Monarch",
        "Tristan, Shadowdancer",
        "Tristan, Shadowreaver",
        "Advent of the Stormcaller", # Separate out Oblation decks
        "Golden Checkmate", # Again, remove oblation
        "Ionized Asceticism", # oblation
    ],
    shortname="Umbra",
)

umbra_guardian.add_subtype(
    "Coup",
    [
        "Beguiling Coup",
    ]
)
umbra_guardian.add_subtype(
    "Control",
    [
        "Regal Inquisition",
    ],
    require_combos=[
        [
            "Grim Pastiche",
            "Profane Bindings",
        ]
    ],
    exclude_cards=[
        "Beguiling Coup",
    ]
)


astra_ranger = add_archetype(
    "Astra Ranger",
    [
        "Constellation's Blessing",
        "Guided Starlight",
        "Meteoric Volley",
        "Sidereal Spellshot",
        "Poised Occlusion",
        "Cosmic Focus",
        "Cometary Vantage",
    ],
    shortname="Astra",
)

water_aetherwing = add_archetype(
    "Water Aetherwing",
    [
        "Aquamirage Whisper"
    ],
    require_combos=[
        [
            "Aquamirage Whisper",
            "Diana, Aether Dilettante",
        ],
        [
            "Aquamirage Whisper",
            "Diana, Keen Huntress",
        ],
        [
            "Aquamirage Whisper",
            "Polkhawk, Boisterous Riot",
        ],
        [
            "Aquamirage Whisper",
            "Polkhawk, Bombastic Shot",
        ]
    ],
    exclude_cards=astra_ranger.require,
    require_types={
        "ACTION": 30,
    },
    shortname="Aetherwing"
)
water_aetherwing.add_subtype(
    "Carpsong",
    [
        "Carpsong Coda",
    ],
    shortname=""
)
water_aetherwing.add_subtype(
    "Non-Carpsong",
    [
        "Aquamirage Whisper",
    ],
    exclude_cards=[
        "Carpsong Coda"
    ],
    shortname=""
)

add_archetype(
    "Fire Aetherwing",
    [
        "Trivariate Dream",
        "Seeker's Aetherwing",
        "Salamander's Breath",
        "Ignition Draw",
    ],
    exclude_cards=astra_ranger.require,
    require_element="Fire",
    require_types={
        "ACTION": 30,
    },
    shortname="Aetherwing"
)

add_archetype(
    "Wakeup Combo",
    [
        "Second Wind",
        "Rallied Advance",
        "Draught of Stamina",
    ],
    exclude_cards=[
        "Seiryuu's Command",
        "Incarnate Majesty",
    ],
    require_combos=[
        [
            "Mad Hatter, Morose Heritor",
            "Ranger Strides",
        ],
        [
            "Invective Instruction",
            "Second Wind",
        ],
        [
            "Ranger Strides",
            "Second Wind",
        ],
        [
            "Invigorating Concoction",
            "Draught of Stamina",
        ]
    ],
    # require_types={
    #     # Compared to "Wind Allies" decks, these decks run far fewer allies
    #     # and really try to combo off by making one tall ally and attacking
    #     # multiple times in one turn.
    #     "ALLY": -21
    # },
    shortname="Wakeup",
)

add_archetype(
    "Horse and Taxes",
    [
        "Vanitas, Dominus Rex",
    ],
    require_combos=[[
        "Dilu, Auspicious Charger",
        "Red Hare, Unrivaled Stallion",
        "Dungeon Guide",
    ]],
    require_element="Fire"
)

add_archetype(
    "Triskit",
    [
        "Triskit, Guidance Angel"
    ]
)

add_archetype(
    "Chess",
    [
        "Field of Ranks and Files",
        "Dropped Band",
        "Summon Pawn",
        "March On",
        "Sacrifice Play",
    ]
)

umbra_alice = add_archetype(
    "Umbra Alice",
    [
        "Maledictum Vitae",
        "Bandersnatch, Fruminous Foe",
        "Remnant of Will",
        "Overflow the Barrow",
        "Lost Promises",
        "Harrow the Saved",
    ],
    shortname="Umbra",
    exclude_cards=[
        "Ciel, Mirage's Grave",
        "Diana, Cursebreaker",
        "Diana, Duskstalker",
        "Tristan, Shadowreaver",
        "Tristan, Shadowdancer",
    ]
)

add_archetype(
    "Whirlpool Mill",
    [
        "Dynastic Whirlpool",
    ],
    shortname="Mill",
)

add_archetype(
    "Luxem Mordred",
    [
        "Luminescent Slash",
        "Excalibur, Cleansing Light",
    ],
    exclude_cards=[
        "Guo Jia, Heaven's Favored",
        "Zander, Blinding Steel",
        "Zander, Corhazi's Chosen",
    ],
    shortname="Luxem",
)
