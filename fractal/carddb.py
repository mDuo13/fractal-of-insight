import json
import re
from logging import warning
from os import scandir

from .cards import REMOVED_FROM_PRXY, INTRODUCED_IN_PRXY, BANLIST

CARDS_FOLDER = "./data/index/"

REMINDER_TEXT_REGEX = re.compile(r"\([^)]{10,}\)") # 10+ is a magic number;
# reserve costs are written in a similar format but the shortest reminder text
# I've found is 15 characters long while the longest reserve cost I've seen
# is 4 characters.

class CardDB:
    """
    Mimics a dictionary of cardname:card_details where card_details are loaded
    from a local cache of GA Index (JSON files), with minor postprocessing.
    The data is not loaded until the first time anything queries it, so that an
    instance of this class can be a shared global in datalayer.py without
    affecting load times when importing other things from datalayer.
    """
    def __init__(self):
        self.data = {}
        self.set_groups = {}
        self.initialized = False
        self.name_casing = {}

    def load(self):
        for entry in scandir(CARDS_FOLDER):
            if entry.is_file() and entry.name[-5:] == ".json" and entry.name[:1] != "_":
                with open(entry) as f:
                    setlist = json.load(f)
                for card in setlist:
                    # cardname = fix_case(card["name"])
                    cardname = self.fix_name(card["name"])
                    card["name"] = cardname

                    o_orients = card["editions"][0].get("other_orientations")
                    if o_orients:
                        card["back"] = o_orients[0]

                    if cardname not in self.data.keys():
                        self.data[cardname] = card
                    else:
                        self.data[cardname]["result_editions"] += card["result_editions"]
        self.load_set_groups()
        for cardname, card in self.data.items():
            self.set_card_defaults(cardname, card)
            self.name_casing[cardname.lower()] = cardname
        self.load_subtypes()
        self.initialized = True
    
    def fix_name(self, cardname):
        """
        Smooth out inconsistencies like with different types of apostrophes
        """
        for key,val in {
            "'S":"'s",
            "’s":"'s",
            "\u2019s": "'s",
        }.items():
            cardname = cardname.replace(key,val)
        return cardname.strip()
    
    def fix_case(self, cardname):
        if not self.initialized:
            self.load()
        cardname = self.fix_name(cardname)
        cn_real = self.name_casing.get(cardname.lower())
        if cn_real:
            return cn_real
        raise KeyError(f"No card found matching cardname {cardname}")

    def load_set_groups(self):
        try:
            with open("data/index/_set-groups.json") as f:
                set_groups_list = json.load(f)
            set_groups_list.reverse() # Put them with, generally, oldest group first
            self.set_groups = {s["name"]:s for s in set_groups_list}
            self.set_groups["Other"] = {"name": "Other", "sets": []}

            grouped_sets = []
            for sg in self.set_groups.values():
                for s in sg["sets"]:
                    if s["prefix"] not in grouped_sets:
                        grouped_sets.append(s["prefix"])

            for card in self.data.values():
                self.add_set_introduced(card)
                for ed in card["result_editions"]:
                    if ed["set"]["prefix"] not in grouped_sets:
                        self.set_groups["Other"]["sets"].append(ed["set"])
                        grouped_sets.append(ed["set"]["prefix"])
            self.set_groups["Other"]["sets"].sort(key=lambda x:x["prefix"])

        except FileNotFoundError:
            print("No data on set groups. Can't determine oldest edition of cards accurately")
            # Fallback method relies on set release_date field which is not a reliable
            # indicator of when a card actually released (mostly because of promos)
            for card in self.data.values():
                eds = sorted(card["editions"], key=lambda x:x["set"]["release_date"])
                oldest_ed = eds[0]
                card["set_introduced"] = oldest_ed["set"]["prefix"]

    def load_subtypes(self):
        stset = set()
        for card in self.data.values():
            stset.update(card["subtypes"])
        self.subtypes = list(stset)
        self.subtypes.sort()

    def add_removed_cards(self):
        """
        Add legacy card data for cards that have been removed from Proxia's Vault
        """
        for cardname, fname in REMOVED_FROM_PRXY.items():
            with open(f"data/index/{fname}") as f:
                old_data = json.load(f)
                for oldcard in old_data:
                    if oldcard["name"] == cardname:
                        self.add_set_introduced(oldcard)
                        oldcard["removed"] = True
                        self.data[cardname] = oldcard
                        break

    def add_set_introduced(self, card):
        """
        Add a "set_introduced" field to each card entry with the name of the
        set group/family where the card was first released.
        """
        if card["name"] in INTRODUCED_IN_PRXY:
            card["set_introduced"] = "Other"
            return

        in_sets = [ed["set"]["prefix"] for ed in card["editions"]]
        found_sg = False
        for prefix in in_sets:
            for sg in self.set_groups.values():
                for sgs in sg["sets"]:
                    if sgs["prefix"] in in_sets:
                        card["set_introduced"] = sg["name"]
                        found_sg = True
                        break
                if found_sg:
                    break
            if found_sg:
                break
        if not found_sg:
            #print("Couldn't find set group for card:", card["name"])
            card["set_introduced"] = "Other"

    def set_card_defaults(self, cardname, card):
        """
        Pick default card image based on lowest rarity edition of card
        (excluding Supporter Packs) and add full name of double-sided cards.
        """
        lowest_rarity = 99
        for ced in card["result_editions"]:
            if ced["set"]["name"][:14] == "Supporter Pack":
                # Skip supporter pack editions since they're always reprints
                continue
            if ced["rarity"] < lowest_rarity:
                lowest_rarity = ced["rarity"]
                lowest_ced = ced
        if lowest_rarity == 99:
            exit(f"Error finding lowest rarity for {cardname}.")
        ed_img = lowest_ced["image"]
        card["img"] = f"https://api.gatcg.com{ed_img}"
        if card.get("back"):
            back_img = card["back"]["edition"]["image"]
            card["back"]["img"] = f"https://api.gatcg.com{back_img}"
            card["fullname"] = f"{card['name']} // {card['back']['name']}"
        else:
            card["fullname"] = card["name"]

    def get_set_groups(self):
        """
        Return a list of set groups / families from Index.
        """
        if not self.initialized:
            self.load()
        return self.set_groups

    def __getitem__(self, item):
        if not self.initialized:
            self.load()
        return self.data[item]

    def __iter__(self):
        if not self.initialized:
            self.load()
        for cardname, card in self.data.items():
            yield cardname, card

    def keys(self):
        if not self.initialized:
            self.load()
        return self.data.keys()

    def values(self):
        if not self.initialized:
            self.load()
        return self.data.values()

    def items(self):
        if not self.initialized:
            self.load()
        return self.data.items()

    def is_valid_in_decklists(self, cardname):
        """
        Return True if the card should appear in standard decklists.
        Return False if the card should not, such as tokens or masteries.
        """
        if cardname not in self.data.keys():
            logging.warning(f"Checking validity of non-card: {cardname}")
            return False
        card = self.data[cardname]
        if "TOKEN" in card["types"]:
            return False
        if "MASTERY" in card["types"]:
            return False
        if "STATUS" in card["types"]:
            return False
        if "GREATER BOON" in card["types"]:
            return False
        if "LESSER BOON" in card["types"]:
            return False
        return True
    
    def is_standard_legal(self, cardname):
        """
        Return True if the card is currently legal in Standard. Use a hard-coded
        BANLIST in addition to Index because Index is sometimes behind.
        """
        if not self.initialized:
            self.load()
        if cardname in BANLIST:
            return False
        card = self.data[cardname]
        if card["legality"] and card["legality"].get("STANDARD"):
            return False
        return True

    def standard_legal(self):
        """
        Iterate over all standard-legal cards in the index.
        """
        for cardname, card in self.data.items():
            if self.is_valid_in_decklists(cardname) and cardname not in BANLIST:
                yield cardname, card
    
    def is_material(self, cardname):
        """
        Returns True if the card is a material deck card.
        Returns False otherwise.
        """
        if not self.initialized:
            self.load()
        card = self.data[cardname]
        if "CHAMPION" in card["types"] or "REGALIA" in card["types"]:
            return True
        return False
    
    def sideboard_points(self, cardname):
        """
        Returns the number of points a card costs in a sideboard, according to
        current standard rules (3 points for material deck or song deck cards;
        1 point for maindeck cards).
        """
        if self.is_material(cardname):
            return 3
        card = self.data[cardname]
        if "UNLOCKABLE" in card["types"]:
            return 3
        return 1

    def has_cr(self, cardname):
        """
        If the card has a collector rare (CSR/CUR/CPR) edition, return the set
        prefix of the set the CR appears in. If a card has multiple CRs, returns
        an arbitrary result out of the possibilities.
        If the card does not have a collector rare, returns an empty string.
        """
        if not self.initialized:
            self.load()
        card = self.data[cardname]
        for res in card["result_editions"]:
            if res["rarity"] >= 7:
                return res["set"]["prefix"]
        return ""

    def editions(self, cardname):
        """
        Return a list of set prefixes (e.g. 'RDO 1st') that a card appears in.
        A prefix can appear twice if a card has multiple versions in the set,
        like Overlapping Visages.
        """
        card = self.data[cardname]
        res = card.get("result_editions",[])
        return [red.get("set",{}).get("prefix","") for red in res]

    def get(self, item, default=None):
        if not self.initialized:
            self.load()
        return self.data.get(item, default)
    
    def get_mindex(self):
        """
        Return a reduced-size version of the full Index data, suitable for
        loading as a JSON dependency for webapps.
        """
        mindex = {}
        for cardname, c in self.data.items():
            if not self.is_valid_in_decklists(cardname):
                continue
            m = {
                "n": c["name"],
                "cl": c["classes"],
                "t": c["types"] or [],
                "st": c["subtypes"] or [],
                "ef": c["effect"] or "",
                "el": c["elements"] or [],
                "i": c["img"],
                "fr": c["set_introduced"],
            }
            if c["speed"]:
                m["fs"] = 1
            if cardname in BANLIST:
                m["bn"] = 1
            elif not self.is_standard_legal(cardname):
                m["bn"] = 2
            m["ef"] = re.sub(REMINDER_TEXT_REGEX, "", m["ef"])
            
            m["in"] = []
            m["rs"] = [] #available rarities
            for ed in c["editions"]:
                if ed["set"]["prefix"] not in m["in"]:
                    m["in"].append(ed["set"]["prefix"])
                if ed["rarity"] not in m["rs"]:
                    m["rs"].append(ed["rarity"])
            
            for nullable_field, abbr in (
                ("durability", "d"),
                ("level", "lv"),
                ("life", "li"),
                ("power", "p"),
                ("cost_memory", "cm"),
                ("cost_reserve", "cr"),
            ):
                if c[nullable_field] is not None:
                    m[abbr] = c[nullable_field]

            mindex[cardname] = m
        mindex["__SET_GROUPS"] = {sg["name"]: [s["prefix"] for s in sg["sets"]]
                                  for sg in self.set_groups.values()}
        return mindex
