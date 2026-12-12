ELEMENTS = [
    "Fire",
    "Water",
    "Wind",
    "Norm",
]

SPECIAL_ELEMENTS = [
    "Exalted",
]

LINEAGE_BREAK = [
    "Allen, Beast Beckoner",
    "Polkhawk, Bombastic Shot",
    "Merlin, Memory Thief",
    "Nico, Whiplash Allure",
    "Mordred, Flawless Blade",
    "Tristan, Grim Stalker",
]

SPIRITTYPES = [
    "Serene",
    "Fragmented",
    "Fortuitous",
]

RARITIES = {
    1: "C",
    2: "U",
    3: "R",
    4: "SR",
    5: "UR",
    6: "PR",
    7: "CSR",
    8: "CUR",
    9: "CPR"
}

# When a card is erratad multiple times, they must be listed oldest first
ERRATA = {
    "Stonescale Band": [{
        "before": 1722841200000, # 2024-08-05
        "img": "https://api.gatcg.com/cards/images/stonescale-band-prxy-002.jpg"
    }],

    "Scepter of Lumina": [{
        "before": 1741334400000, #2025-03-07
        "img": "https://api.gatcg.com/cards/images/scepter-of-lumina-prxy-001.jpg"
    }],

    "Polaris, Twinkling Cauldron": [{
        "before": 1753419600000, #2025-07-25 in CST
        "img": "https://api.gatcg.com/cards/images/polaris-twinkling-cauldron-prxy-006.jpg"
    }],

    "Mantle of the Abyss": [{
        "before": 1776661200000, #2026-04-20 in CDT
        "img": "https://api.gatcg.com/cards/images/variants/Px9rTt07vl.jpg"
    }],

    "Clarent, Reimagined": [{
        "before": 1782709200000, #2026-06-29 in CDT
        "img": "https://api.gatcg.com/cards/images/variants/ZjCXXfOcPi.jpg"
    },{
        "before": 1796965200000, # 2026-12-11 in CDT
        "img": "https://api.gatcg.com/cards/images/variants/Gn4makgRO9.jpg"
    }],

    "Reciprocity, Dorumegia's Call": [{
        "before": 1782709200000, # also 2026-06-29 in CDT
        "img": "https://api.gatcg.com/cards/images/variants/8aOty0f2az.jpg"
    }],
}

BANLIST = [
    "Sword of Avarice",
    "Reckless Conversion",
    "Crystal of Empowerment",
    "Corhazi Outlook",
    "Erupting Rhapsody",
#    "Baby Gray Slime", # unbanned!
    "Icebound Slam",
    "Dissonant Fractal",
    "Lost in Thought",
    "Rile the Abyss",
    "Unmake Duality",
    "Baby Green Slime",
    "Carpsong Coda",
    "Grim Pastiche",
    "Ranger Strides",
    "Chalice of Blood",
    # Seasonal banlist:
    "Burst Asunder",
    "Abnegation",
    "Mend Flesh",
]

INTRODUCED_IN_PRXY = [
    # Cards that were first introduced via Proxia's Vault and then later
    # printed in a non-Proxia's Vault set
    "Nullifying Mirror",
    "Purifying Thurible",
    "Zander, Deft Executor",
    "Polaris, Twinkling Cauldron",
    "Insignia of the Corhazi",
]

REMOVED_FROM_PRXY = {
    # "Purifying Thurible": "_PRXY_with_Thurible.json" # returned via PTM
}

PRIZE_EQUIVALENTS = {
    "Apotheosis Rite": "Grand Crusader's Ring",
    "Sacramental Rite": "Quicksilver Grail",
    "Transcendental Rite": "Imperial Seal",
    "Morrigan, Lost Spirit": "Lost Spirit",
    "Priscilla, Lost Spirit": "Lost Spirit",
    "Dinah, Lost Spirit": "Lost Spirit",
    "Shira, Lost Spirit": "Lost Spirit",
    "Aithne, Spirit of Fire": "Spirit of Fire",
    "Vyra, Spirit of Fire": "Spirit of Fire",
    "Hanabi, Spirit of Fire": "Spirit of Fire",
    "Sabrina, Spirit of Water": "Spirit of Water",
    "Minthe, Spirit of Water": "Spirit of Water",
    "Miao, Spirit of Water": "Spirit of Water",
    "Gwendolyn, Spirit of Wind": "Spirit of Wind",
    "Brissa, Spirit of Wind": "Spirit of Wind",
    "Kaze, Spirit of Wind": "Spirit of Wind",
}
