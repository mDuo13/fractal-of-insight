from collections import defaultdict
from logging import warning
import re

from .player import Entrant, JudgeEvt
from .battlechart import BattleChart
from .datalayer import get_event, get_event_videos, get_card_img, get_event_refracted_achievements, get_invite_points
from .archetypes import ARCHETYPES
from .cards import ELEMENTS
from .season import SEASONS
from .shared import EVENT_TYPES, TEAM_STANDARD, ms_to_date, date_from_isodt, ms_from_dt
from .stats import ElementStats, ArcheStats, ChampStats, RegionStats, ConvRateStats
from .config import TOP_CUTOFF

class IsTeamEvent(Exception):
    pass

class NotStarted(Exception):
    pass

def pct_with_archetype(players, arche):
    nom = 0
    for p in players:
        if p.deck and arche in p.deck.archetypes:
            nom += 1
    dec = nom / len(players)
    return round(dec*100, 1)

class OmniEvent:
    def __init__(self, evt_id, force_redownload=False, save=True):
        self.id = evt_id
        self.evt = get_event(self.id, force_redownload=force_redownload, save=save)
        if self.evt["status"] not in ("started", "completable", "complete"):
            raise NotStarted
        if self.evt["format"] == TEAM_STANDARD and not isinstance(self, Team3v3Event):
            raise IsTeamEvent
        if self.evt["api_version"] == "internal_v1":
            self.load_from_v1()
        elif self.evt["api_version"] == "hybrid_v1":
            self.load_from_hybrid()
        else:
            raise Exception(f"Unknown api_version: {self.evt['api_version']}")
        self.load_invite_points()
        self.analyze_invites()
    
    def load_from_hybrid(self):
        self.status = self.evt["status"]
        self.format = self.evt["format"]
        self.matchformat_swiss = self.evt["swissMatchConfig"]
        self.matchformat_topcut = self.evt["singleEliminationMatchConfig"]
        self.name = self.evt["name"]
        self.host = self.evt["host"]["name"]
        self.fix_generic_name()
        
        if self.evt.get("dateStarted"):
            self.date = date_from_isodt(self.evt["dateStarted"])
            self.start_time = ms_from_dt(self.evt["dateStarted"])
        else:
            self.date = date_from_isodt(self.evt["date"])
            self.start_time = ms_from_dt(self.evt["date"])

        if "season" in self.evt:
            self.season_data = self.evt["season"]
            self.track_elo = True
            if self.evt["season"]["name"] in SEASONS.keys():
                self.season = SEASONS[self.evt["season"]["name"]]
            else:
                warning(f"Unknown season: {self.evt['season']['name']}")
                self.season = 'OTHER'
        else:
            self.season_data = {}
            self.season = "OFF"
            self.track_elo = False
        
        self.category = EVENT_TYPES.get(self.evt["category"], {"name": "Unknown"})
        self.country = self.evt["host"].get("addressCountryCode", "")
        self.address = self.evt["host"]["address"]
        self.rounds = self.evt["swissRounds"]
        self.topCutSize = self.evt["singleEliminationCutSize"]
        # At 3pts/win and 1pt/draw, anyone with over 1.5 points/rnd
        # has a theoretical "win rate" of > 50% of possible matches
        # (e.g. missing day 2 is like losing all your day 2 games)
        self.fiftypct_points = self.rounds * 1.5
        

        self.judges = [JudgeEvt(jdata, self) for jdata in self.evt.get("judges", [])]


        self.winner = None
        self.load_players() # populates self.players, self.num_decklists, self.decklist_status

        self.load_videos()
        self.load_refracted_achievements() # populates self.is_refracted
        self.analyze() #populates self.elements, archedata, champdata, draw_pct, nat_draw_pct
        self.battlechart = self.calc_headtohead(track_elo=self.track_elo)
        self.bc_top = self.calc_headtohead(TOP_CUTOFF)
        if not isinstance(self, Team3v3Event):
            self.parse_top_cut() # populates self.top_cut
            # For Team3v3, this needs to happen after parse_teams()
        self.analyze_day2()

    def load_from_v1(self):
        self.status = self.evt["status"]
        self.format = self.evt["format"]
        self.matchformat_swiss = self.evt["matchConfigSwiss"]
        self.matchformat_topcut = self.evt.get("matchConfigSingleElim")
        self.name = self.evt["name"]
        self.host = self.evt["store"]["name"]
        self.fix_generic_name()
        self.date = ms_to_date(self.evt["startAt"])
        if self.evt.get("stages", []) and self.evt["stages"][0].get("startedAt"):
            # Actual stage 1 start time
            self.start_time = self.evt["stages"][0]["startedAt"]
        else:
            self.start_time = self.evt["startAt"] # Scheduled start time
        if "season" in self.evt:
            self.season_data = self.evt["season"]
            self.track_elo = True
            if self.evt["season"]["name"] in SEASONS.keys():
                self.season = SEASONS[self.evt["season"]["name"]]
            else:
                warning(f"Unknown season: {self.evt['season']['name']}")
                self.season = 'OTHER'
        else:
            self.season = "OFF"
            self.season_data = {}
            self.track_elo = False
        self.category = EVENT_TYPES.get(self.evt["category"], {"name": "Unknown"})
        self.country = self.evt.get("addressCountryCode", "")
        self.address = self.evt.get("address")
        self.rounds = self.evt["rounds"]
        self.topCutSize = int(self.evt.get("cutSize", 0))
        # At 3pts/win and 1pt/draw, anyone with over 1.5 points/rnd
        # has a theoretical "win rate" of > 50% of possible matches
        # (e.g. missing day 2 is like losing all your day 2 games)
        self.fiftypct_points = self.rounds * 1.5

        self.judges = [JudgeEvt(jdata, self) for jdata in self.evt.get("judges", [])]


        self.winner = None
        self.load_players() # populates self.players, self.num_decklists, self.decklist_status
        self.load_videos()
        self.load_refracted_achievements() # populates self.is_refracted
        self.analyze() #populates self.elements, archedata, champdata, draw_pct, nat_draw_pct
        self.battlechart = self.calc_headtohead(track_elo=self.track_elo)
        self.bc_top = self.calc_headtohead(TOP_CUTOFF)
        if not isinstance(self, Team3v3Event):
            self.parse_top_cut() # populates self.top_cut
            # For Team3v3, this needs to happen after parse_teams()
        self.analyze_day2()

    def fix_generic_name(self):
        GENERIC_WORDS = [w.lower() for w in [
            "Grand",
            "Archive",
            "TCG",
            "GA",
            "Storechamp",
            "Store",
            "店家冠軍賽",
            "Championships",
            "Championship",
            "Champion",
            "Champs",
            "Champ",
            "Constructed",
            "Locals",
            "Regionals",
            "Regional",
            "Tournament",
            "Event",
            "Mercurial", "Heart",
            "Mortal", "Ambition",
            "Abyssal", "Heaven",
            "Distorted", "Reflections",
            "Phantom", "Monarch", "Monarchs",
            "Radiant", "Origin", "Origins",
            "Asphodel", "Paradise",
            "Standard",
            "Constructed",
            "DOA", "FTC", "ALC", "MRC", "AMB", "HVN", "DTR", "PTM", "RDO", "PRD",
            "Season",
            "3v3","Team"
        ]]
        name_words = re.split(r"\W+", self.name.lower())
        testname = ""
        for word in name_words:
            if word not in GENERIC_WORDS:
                testname += word
        if not testname:
            # add the store name to make it less generic
            self.name = self.host + " " + self.name

    def load_players(self):
        self.num_decklists = 0
        self.players = []
        for pdata in self.evt["players"]:
            p = Entrant(pdata, self.id, self)
            self.players.append(p)
            if p.deck:
                self.num_decklists += 1
        self.players.sort(key=lambda x:x.sortkey(), reverse=True)
        for i,p in enumerate(self.players):
            p.placement = i+1
        self.pdict = {p.id: p for p in self.players}
        if self.num_decklists == len(self.players):
            self.decklist_status = "full"
        elif self.num_decklists == 0:
            self.decklist_status = "none"
        else:
            self.decklist_status = "partial"
        if self.track_elo:
            self.average_elo = round(sum([p.elo for p in self.players if p.elo != "Unknown"]) / len(self.players), 1)

    def load_videos(self):
        self.videos = get_event_videos(self.id)
        for vid in self.videos:
            stage = vid.get("stage", 1)
            rnd = vid["round"]
            p1 = vid["p1"]
            p2 = vid["p2"]
            #print(f"adding match vid. stage {stage}, round {rnd}, #{p1} vs #{p2}")
            matches = self.evt["stages"][stage - 1]["rounds"][rnd - 1]["matches"]
            for m in matches:
                if m["pairing"][0]["id"] in (p1,p2) and m["pairing"][1]["id"] in (p1,p2):
                    m["video"] = vid["link"]
                    viddata = {
                        "p1": self.pdict[p1],
                        "p2": self.pdict[p2],
                        "link": vid["link"],
                        "event": self,
                        "stage": stage,
                        "round": rnd
                    }
                    for pn in (p1, p2):
                        if self.category['shortname'] == "worlds" and stage > 1:
                            # Top cut deck
                            d = self.pdict[pn].topcut_deck
                            viddata["is_topcut"] = True
                        else:
                            d = self.pdict[pn].deck
                            viddata["is_topcut"] = False
                        if d and viddata not in d.videos:
                            d.videos.append(viddata)

    def load_refracted_achievements(self):
        self.refracted_achievements, self.is_refracted = get_event_refracted_achievements(self.id)
        for ra in self.refracted_achievements:
            pid = ra.get("player")
            if not pid or pid not in self.pdict.keys():
                print(f"Refracted: bad player ID #{pid} for this event?")
                continue
            # FF: validate round/stage data for achievement
    
    def day2players(self):
        if self.evt.get("keepN"): # Has API v1 style day 2 data
            keepN = self.evt["keepN"]
            # TODO: maybe use "prior drops" data to include players who
            # qualified but dropped without playing in day 2?
            # (Note: I am not sure if this comment is out of date. I vaguely
            # remember fixing this already, but it only applies to the old
            # omnidex API, not the official one.)
            day2_start = keepN[0]['round']
            stage1 = self.evt['stages'][0]
            if len(stage1['rounds']) <= day2_start:
                # Occasionally a store champs is structured this way but
                # then is ended without actually going to a cut
                # print("Day 2 cutoff not ready yet")
                return
            d2r1pairings = stage1['rounds'][day2_start]["pairings"]
            d2players = [self.pdict[pid] for pid in d2r1pairings.values()]
            # Add players who qualified but dropped
            for pid in keepN[0].get("priorDrops", []):
                d2players.append(self.pdict[pid]) #TODO: string or int?
            return d2players

        elif self.category['shortname'] in ('ascent', 'nationals'):
            n = len(self.players)
            if n < 257:
                cutoff = 16
            if 256 < n < 513:
                cutoff = 18
            if n >= 512:
                cutoff = 18 # but there are 5 Swiss rounds on day 2
            return [p for p in self.players if p.score >= cutoff]
        
        else:
            return []
    
    def load_invite_points(self):
        if self.status != "complete":
            self.invites = 0
            self.invites_estimated = True
            return
        cat = self.category["shortname"]
        invites = get_invite_points(self.id)
        if invites is None:
            # Estimate how many invites were given out
            if cat == "store-champs":
                self.invites = 1
                self.invites_estimated = False
                # self.players[0].invited = True
                if self.winner:
                    self.winner.invited = True
            elif cat == "ascent":
                d2p = self.day2players()
                self.invites = len(d2p)
                for p in d2p:
                    p.invited = True
                self.invites_estimated = False
            elif cat == "regionals":
                n = len(self.players)
                # Estimate invites given out based on event size, per
                # https://ga-mainsite-common.s3.us-west-2.amazonaws.com/media/GA_Regionals_Operations_Doc_PRD_15cfe8b3de.pdf?updated_at=2026-09-14T17:37:05.489Z
                if n < 32:
                    self.invites = 4
                elif n <= 85: # Official policy is 85
                    self.invites = 8
                elif n <= 220:
                    self.invites = 16
                elif n <= 499:
                    self.invites = 32
                else:
                    self.invites = 64
                
                for p in self.players[:self.invites]:
                    p.invited = True
                self.invites_estimated = True
            else:
                self.invites = 0
                self.invites_estimated = False
        else:
            # Invites were given out to the top-placing N players.
            self.invites_estimated = False
            self.invites = invites
            for p in self.players[:self.invites]:
                p.invited = True
        

    def analyze(self):
        self.elements = ElementStats()
        self.archedata = ArcheStats()
        self.champdata = ChampStats()
        self.regiondata = RegionStats()
        for p in self.players:
            if p.deck:
                self.elements.add_deck(p.deck)
                self.archedata.add_deck(p.deck)
                self.champdata.add_deck(p.deck)
            else:
                self.elements.add_unknown()
                self.archedata.add_unknown()
                self.champdata.add_unknown()
            self.regiondata.add_player(p)
        self.calc_draw_pct()
        self.calc_sideboards()

    def analyze_day2(self):
        day2players = self.day2players()
        if day2players:
            self.day2stats = {
                "elements": ElementStats(),
                "archedata": ArcheStats(),
                "champdata": ChampStats(),
                "regiondata": RegionStats(),
            }
            for p in day2players:
                if p.deck:
                    self.day2stats['elements'].add_deck(p.deck)
                    self.day2stats['archedata'].add_deck(p.deck)
                    self.day2stats['champdata'].add_deck(p.deck)
                else:
                    self.day2stats['elements'].add_unknown()
                    self.day2stats['archedata'].add_unknown()
                    self.day2stats['champdata'].add_unknown()
                self.day2stats['regiondata'].add_player(p)
            
            # Conversion rate stats
            self.conversion_rate = {
                "elements": {},
                "archedata": {},
                "champdata": {},
            }
            bcr = len(day2players) / len(self.players) # base conversion rate
            self.bcr = round(100*bcr, 1)

            self.conversion_rate["elements"] = ConvRateStats(
                self.elements,
                self.day2stats["elements"],
                bcr
            )
            # for el, d2_quant, d2_pct in self.day2stats["elements"]:
            #     d1_quant, d1_pct = self.elements[el]
            #     self.conversion_rate["elements"][el] = calc_conversion(
            #         d1_quant, d2_quant, bcr
            #     )
            
            self.conversion_rate["archedata"] = ConvRateStats(
                self.archedata,
                self.day2stats["archedata"],
                bcr
            )
            # conversions_arche = []
            # for arche, d1_pct, d1_quant, d1_elstats in self.archedata:
            #     if self.day2stats["archedata"].exists_for(arche):
            #         d2_quant, d2_pct, d2_elstats = self.day2stats["archedata"][arche]
            #     else:
            #         d2_quant = 0
            #     conversions_arche.append( (arche, calc_conversion(
            #         d1_quant, d2_quant, bcr
            #     )) )
            # conversions_arche.sort(key=lambda x:x[1]["day2"], reverse=True)
            # self.conversion_rate["archedata"] = {k:v for k,v in conversions_arche}
            
            self.conversion_rate["champdata"] = ConvRateStats(
                self.champdata,
                self.day2stats["champdata"],
                bcr
            )
            # conversions_champ = []
            # for champ, d1_pct, d1_quant, d1_elstats in self.champdata:
            #     if self.day2stats["champdata"].exists_for(champ):
            #         d2_quant, d2_pct, d2_elstats = self.day2stats["champdata"][champ]
            #     else:
            #         d2_quant = 0
            #     conversions_champ.append( (champ, calc_conversion(
            #         d1_quant, d2_quant, bcr
            #     )) )
            # conversions_champ.sort(key=lambda x:x[1]["day2"], reverse=True)
            # self.conversion_rate["champdata"] = {k:v for k,v in conversions_champ}


        if self.top_cut:
            self.topcutstats = {
                "elements": ElementStats(),
                "archedata": ArcheStats(),
                "champdata": ChampStats(),
                "regiondata": RegionStats(),
            }
            for p in self.top_cut:
                if p.deck:
                    self.topcutstats['elements'].add_deck(p.deck)
                    self.topcutstats['archedata'].add_deck(p.deck)
                    self.topcutstats['champdata'].add_deck(p.deck)
                else:
                    self.topcutstats['elements'].add_unknown()
                    self.topcutstats['archedata'].add_unknown()
                    self.topcutstats['champdata'].add_unknown()
                self.topcutstats['regiondata'].add_player(p)
        
    def analyze_invites(self):
        """
        Add analysis of players who earned invites, in cases where that's not
        a day 2, i.e. for most regionals. To be called after load_invite_points()
        """
        if self.invites > 1 and not self.day2players():
            #TODO: handle cases with a top cut also, if those exist.
            self.invitecutstats = {
                "elements": ElementStats(),
                "archedata": ArcheStats(),
                "champdata": ChampStats(),
                "regiondata": RegionStats(),
            }
            for p in self.players:
                if p.invited:
                    if p.deck:
                        self.invitecutstats['elements'].add_deck(p.deck)
                        self.invitecutstats['archedata'].add_deck(p.deck)
                        self.invitecutstats['champdata'].add_deck(p.deck)
                    else:
                        self.invitecutstats['elements'].add_unknown()
                        self.invitecutstats['archedata'].add_unknown()
                        self.invitecutstats['champdata'].add_unknown()
                    self.invitecutstats['regiondata'].add_player(p)
            
            bcr = self.invites / len(self.players)
            self.invite_conversions = {}
            self.invite_conversions["elements"] = ConvRateStats(
                self.elements,
                self.invitecutstats["elements"],
                bcr
            )
            self.invite_conversions["archedata"] = ConvRateStats(
                self.archedata,
                self.invitecutstats["archedata"],
                bcr
            )
            self.invite_conversions["champdata"] = ConvRateStats(
                self.champdata,
                self.invitecutstats["champdata"],
                bcr
            )
            self.invite_bcr = round(100 * bcr, 1)
        else:
            self.invite_conversions = {}


    def parse_top_cut(self):
        # Known bug: top cut wrong if Fractal updates while top cut is ongoing
        self.top_cut = []
        if not self.topCutSize: # Swiss rounds only
            if self.status != "complete":
                self.winner = None
            elif self.format != TEAM_STANDARD:
                self.winner = self.players[0]
            elif self.format == TEAM_STANDARD:
                self.winning_team = self.top_swiss_team
            return

        finalstage = self.evt["stages"][-1]
        if finalstage["type"] != "single-elimination":
            print("Final stage isn't single elim??", finalstage)
            return

        for rnd in finalstage["rounds"]:
            if rnd == finalstage["rounds"][-1]:
                # Final stage of single elim needs special treatment
                tier = []
                matches = rnd["matches"]
                if len(matches) > 1:
                    if len(matches) > 2:
                        warning("3+ matches in final stage of single-elim?")

                    if self.format == TEAM_STANDARD:
                        bronze_contenders = [t.name.lower() for t in self.top_cut[-2:]]
                    else:
                        bronze_contenders = [p.id for p in self.top_cut[-2:]]

                    m0p0id = matches[0]["pairing"][0]["id"]
                    if self.format == TEAM_STANDARD:
                        # team standard IDs are inconsistently cased strings, so fix.
                        m0p0id = m0p0id.lower()
                    if m0p0id in bronze_contenders:
                        bronze_match = matches[0]
                        finals_match = matches[1]
                    else:
                        bronze_match = matches[1]
                        finals_match = matches[0]

                else:
                    bronze_match = None
                    finals_match = matches[0]

                if bronze_match:
                    if bronze_match["pairing"][0]["status"] == "loser":
                        place4_id = bronze_match["pairing"][0]["id"]
                        place3_id = bronze_match["pairing"][1]["id"]
                    else:
                        place3_id = bronze_match["pairing"][0]["id"]
                        place4_id = bronze_match["pairing"][1]["id"]
                    
                    if self.format == TEAM_STANDARD:
                        tier.append(self.teams[place4_id.lower()])
                        tier.append(self.teams[place3_id.lower()])
                        self.teams[place3_id.lower()].topcut_wins += 1
                    else:
                        tier.append(self.pdict[place4_id])
                        tier.append(self.pdict[place3_id])
                        self.pdict[place3_id].topcut_wins += 1
                    # Remove 3rd/4th from top cut list so we can re-add them in
                    # the correct order below
                    self.top_cut = self.top_cut[:-2]

                if finals_match["pairing"][0]["status"] == "loser":
                    place2_id = finals_match["pairing"][0]["id"]
                    place1_id = finals_match["pairing"][1]["id"]
                else:
                    place1_id = finals_match["pairing"][0]["id"]
                    place2_id = finals_match["pairing"][1]["id"]
                if self.format == TEAM_STANDARD:
                    tier.append(self.teams[place2_id.lower()])
                    tier.append(self.teams[place1_id.lower()])
                    self.teams[place1_id.lower()].topcut_wins += 1
                else:
                    tier.append(self.pdict[place2_id])
                    tier.append(self.pdict[place1_id])
                    self.pdict[place1_id].topcut_wins += 1

            else:
                tier = []
                for match in rnd["matches"]:
                    if len(match["pairing"]) == 1:
                        # Byes in single-elim are very rare, but can happen
                        winner_id = match["pairing"][0]["id"]
                        if self.format == TEAM_STANDARD:
                            self.teams[winner_id.lower()].topcut_wins += 1
                        else:
                            self.pdict[winner_id].topcut_wins += 1
                    elif match["pairing"][0]["status"] == "loser":
                        loser_id = match["pairing"][0]["id"]
                        winner_id = match["pairing"][1]["id"]
                        if self.format == TEAM_STANDARD:
                            tier.append(self.teams[loser_id.lower()])
                            self.teams[winner_id.lower()].topcut_wins += 1
                        else:
                            tier.append(self.pdict[loser_id])
                            self.pdict[winner_id].topcut_wins += 1
                    elif match["pairing"][1]["status"] == "loser":
                        loser_id = match["pairing"][1]["id"]
                        winner_id = match["pairing"][0]["id"]
                        if self.format == TEAM_STANDARD:
                            tier.append(self.teams[loser_id.lower()])
                            self.teams[winner_id.lower()].topcut_wins += 1
                        else:
                            tier.append(self.pdict[loser_id])
                            self.pdict[winner_id].topcut_wins += 1
                    else:
                        print("No loser in single-elim match?", match)
                tier.sort(key=lambda x:x.sortkey())

            self.top_cut += tier

        self.top_cut.reverse()
        # Correct placement for top cut
        for i,p in enumerate(self.top_cut):
            p.placement = i+1
        if self.status == "complete":
            if self.top_cut:
                self.winner = self.top_cut[0]
            else:
                # print(f"No top cut for finished event with scheduled top cut? Omni ID #{self.id}")
                self.winner = self.players[0]
        if self.format == TEAM_STANDARD:
            self.winner = None # use self.winning_team instead
            self.winning_team = self.top_cut[0]

    def calc_draw_pct(self):
        total_matches = 0
        ties = 0
        ties_not_00 = 0
        for stage in self.evt["stages"]:
            for rnd in stage["rounds"]:
                for match in rnd["matches"]:
                    if match["status"] == "started" or len(match["pairing"]) < 2:
                        # bye or ongoing match. Don't count it.
                        continue
                    total_matches += 1
                    if match["pairing"][0]["score"] == match["pairing"][1]["score"]:
                        ties += 1
                        if match["pairing"][0]["score"] != 0:
                            ties_not_00 += 1
        self.total_matches = total_matches
        self.draws = ties
        self.nat_draws = ties_not_00
        self.draw_pct = round(100*ties/total_matches, 1)
        self.nat_draw_pct = round(100*ties_not_00/total_matches, 1)

    def calc_sideboards(self):
        total_decks = 0
        sb_cards = defaultdict(int)

        for p in self.players:
            if p.deck:
                total_decks += 1
                for card_o in p.deck.side:
                    sb_cards[card_o["card"]] += 1
        sb_main_cards = defaultdict(int)
        for cardname in sb_cards.keys():
            for p in self.players:
                if p.deck:
                    if p.deck.quantity_of(cardname, search_sections=("sideboard",)):
                        # Skip decks that have the card boarded already
                        continue
                    if p.deck.quantity_of(cardname):
                        sb_main_cards[cardname] += 1

        sb_cards_sorted = []
        self.sideboard_stats = [{
                            "card": card,
                            "pct": round(100*cc/total_decks,1),
                            "mb_pct": round(100*sb_main_cards[card]/total_decks,1),
                            "img": get_card_img(card),
                           } for card, cc in sb_cards.items()]
        self.sideboard_stats.sort(key=lambda x:x["pct"], reverse=True)


    def calc_headtohead(self, threshold=None, track_elo=False):
        return BattleChart.from_event(self, threshold=threshold, track_elo=track_elo)


    def __repr__(self):
        return f"Event#{self.id}"



class Team:
    def __init__(self, data):
        self.data = data
        self.name = data["name"]
        self.members = []

        self.wins = data["statsWins"]
        self.losses = data["statsLosses"]
        self.ties = data["statsTies"]
        self.byes = data["statsByes"]
        self.score = data["statsScore"]
        self.omw = data["statsPercentOMW"]
        self.gwp = data["statsPercentGW"]
        self.ogw = data["statsPercentOGW"]
        self.record = f"{self.wins + self.byes}-{self.losses}-{self.ties}"
        self.topcut_wins = 0

    def sortkey(self):
        return self.score + (self.omw/100) + (self.gwp / 100000) + (self.ogw / 10000000)

class SeatIn3v3:
    def __init__(self, i):
        self.letter = ["A","B","C"][i]
        self.elements = ElementStats()
        self.archedata = ArcheStats()
        self.champdata = ChampStats()

class Team3v3Event(OmniEvent):
    def __init__(self, evt_id, force_redownload=False):
        super().__init__(evt_id, force_redownload)
        self.winning_team = None
        self.parse_teams()
        self.fix_placement()
        self.parse_top_cut()
        self.analyze_seats()

    def parse_teams(self):
        teams = []
        for teamdata in self.evt["teams"]:
            # Sanity check team data because Omni includes bunk teams sometimes now...
            if teamdata.get("statsWins") == None:
                # Probably a team that got dropped?
                continue
            if teamdata.get("players") == []:
                # Team whose players never showed?
                continue
            team = Team(teamdata)
            teamplayers = []
            for p in self.players:
                if p.team == team.name:
                    teamplayers.append(p)
            teamplayers.sort(key=lambda x:x.seat)
            team.members = teamplayers
            teams.append(team)

        teams.sort(key=lambda x:x.sortkey(), reverse=True)
        self.teams = {t.name.lower(): t for t in teams}
        self.top_swiss_team = teams[0]

    def fix_placement(self):
        for i, team in enumerate(self.teams.values()):
            team.placement = i+1
            for p in team.members:
                p.placement = i+1

    def analyze_seats(self):
        self.seatdata = [SeatIn3v3(i) for i in range(3)]
        for team in self.teams.values():
            for i,p in enumerate(team.members):
                seat = self.seatdata[i]
                if p.deck:
                    seat.elements.add_deck(p.deck)
                    seat.archedata.add_deck(p.deck)
                    seat.champdata.add_deck(p.deck)
                else:
                    seat.elements.add_unknown()
                    seat.archedata.add_unknown()
                    seat.champdata.add_unknown()


    def calc_headtohead(self, threshold=None, track_elo=False):
        # Nah, it's just team standard.
        return {}
    
    def load_invite_points(self):
        # TODO: maybe eventually
        self.invites = 0
        self.invites_estimated = True

    def analyze_day2(self):
        # Maybe someday.
        pass
