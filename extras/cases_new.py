"""
extras/cases_new.py — новые ДОРОГИЕ кейсы (от 200 000 PTS): 2 по Dota 2 и 2 по CS2, с настоящими предметами.

Формат такой же, как у DOTA_CASES / CS2_CASES в extras/catalog.py (подключаются туда одной строкой в конец
ALL_CASES — номера и картинки старых кейсов не сдвигаются):
  (название, цена в $, файл картинки без .webp)
  * Dota 2: 1 $ = 1000 PTS (DOTA_RATE), картинки — web/dota/<img>.webp;
  * CS2:    1 $ = 100 PTS (CS2_RATE),   картинки — web/cs2/<img>.webp.
Шансы подбираются под заданный RTP тем же решателем (catalog.solve_weights), шанс на экране == реальному.

Цены — снимок рынка на ноябрь 2026:
  * Dota 2 — самая низкая цена на Торговой площадке Steam (рейтинг dota2skins.app, 9.11.2026);
    дешёвые предметы (арканы, Blade of Tears и т. п.) и Dragonclaw Hook — те же цены, что в старых кейсах;
  * CS2 — примерные цены Field-Tested (Dragon Lore — Factory New; ножи Doppler/Fade — Factory New).
Обложки кейсов: tools/gen_new_case_covers.py → web/cases/<key>.webp.
"""

RARITY_REL = (0.5, 1.0, 2.5, 5.0)   # доля от цены кейса: < 0.5 Common, < 1 Rare, < 2.5 Epic, < 5 Legendary, иначе Immortal


def rarity_rel(price, case_price, cuts=RARITY_REL):
    """Редкость в дорогих кейсах — относительно цены кейса (по абсолютной цене в них всё было бы Immortal)."""
    m = price / case_price
    for cut, name in zip(cuts, ("Common", "Rare", "Epic", "Legendary")):
        if m < cut:
            return name
    return "Immortal"


NEW_DOTA_CASES = [
    dict(
        key="dota_crimson", name="Dota 2: Багровый свидетель", price=250_000, rtp=0.94, hue=355, real=True, rarity_rel=RARITY_REL,
        image="/web/cases/dota_crimson.webp",
        desc="Редчайшие Crimson Witness-предметы, Dragonclaw Hook и Transversant Soul за $1800.",
        items=[
            ("Blade of Tears", 34.50, "blade_of_tears"),
            ("Fractal Horns of Inner Abysm", 35.32, "fractal_horns_of_inner_abysm"),
            ("Concord Reversion", 41.00, "concord_reversion"),
            ("Dragonclaw Hook", 403.13, "dragonclaw_hook"),
            ("Avowance of the Crimson Witness", 437.47, "avowance_of_the_crimson_witness"),
            ("Lash of the Lizard Kin of the Crimson Witness", 450.00, "lash_of_the_lizard_kin_of_the_crimson_witness"),
            ("God's Mercy of the Crimson Witness", 467.41, "gods_mercy_of_the_crimson_witness"),
            ("Mask of Metira of the Crimson Witness", 474.61, "mask_of_metira_of_the_crimson_witness"),
            ("Eyes of Ardenok of the Crimson Witness", 493.00, "eyes_of_ardenok_of_the_crimson_witness"),
            ("Primal Peacemaker of the Crimson Witness", 597.03, "primal_peacemaker_of_the_crimson_witness"),
            ("Crimson Mournful Reverie", 796.28, "crimson_mournful_reverie"),
            ("Bracers of Aeons of the Crimson Witness", 1232.53, "bracers_of_aeons_of_the_crimson_witness"),
            ("Crimson Edict of Shadows", 1505.49, "crimson_edict_of_shadows"),
            ("Transversant Soul of the Crimson Witness", 1800.00, "transversant_soul_of_the_crimson_witness"),
        ],
    ),
    dict(
        key="dota_roshan", name="Dota 2: Сокровища Рошана", price=500_000, rtp=0.95, hue=200, real=True, rarity_rel=RARITY_REL,
        image="/web/cases/dota_roshan.webp",
        desc="Легендарные детёныши Рошана, золотые Immortal, Monarch Bow и Crimson Unbroken Fealty за $1800.",
        items=[
            ("Manifold Paradox", 26.50, "manifold_paradox"),
            ("Bladeform Legacy", 29.98, "bladeform_legacy"),
            ("The Magus Cypher", 31.41, "the_magus_cypher"),
            ("Flockheart's Gamble", 32.91, "flockhearts_gamble"),
            ("Golden Floodmask", 439.36, "golden_floodmask"),
            ("Golden Shards of Exile", 499.92, "golden_shards_of_exile"),
            ("Golden Staff of Perplex", 599.88, "golden_staff_of_perplex"),
            ("Monarch Bow", 715.49, "monarch_bow"),
            ("Golden Silent Wake", 892.66, "golden_silent_wake"),
            ("The Defense Season 2 War Dog", 920.00, "the_defense_season_2_war_dog"),
            ("Servant of Scree'Auk Baby Roshan", 1089.28, "servant_of_screeauk_baby_roshan"),
            ("Gingerbread Baby Roshan", 1100.00, "gingerbread_baby_roshan"),
            ("Honey Heist Baby Roshan", 1366.86, "honey_heist_baby_roshan"),
            ("Ice Baby Roshan", 1539.82, "ice_baby_roshan"),
            ("Golden Ornithomancer Mantle of the Benefactor", 1619.86, "golden_ornithomancer_mantle_of_the_benefactor"),
            ("Crimson Unbroken Fealty", 1799.75, "crimson_unbroken_fealty"),
        ],
    ),
]

NEW_CS2_CASES = [
    dict(
        key="cs2_knives", name="CS2: Ножи и перчатки", price=200_000, rtp=0.94, hue=300, real=True, rarity_rel=RARITY_REL,
        rate=100, dir="cs2", image="/web/cases/cs2_knives.webp",
        desc="Только ★: Karambit Doppler Sapphire, Butterfly Crimson Web, перчатки Hedge Maze и Pandora's Box.",
        items=[
            ("★ Shadow Daggers | Fade", 250.00, "shadow_daggers_fade"),
            ("★ Flip Knife | Doppler", 550.00, "flip_knife_doppler"),
            ("★ Bayonet | Marble Fade", 900.00, "bayonet_marble_fade"),
            ("★ Talon Knife | Fade", 1300.00, "talon_knife_fade"),
            ("★ M9 Bayonet | Marble Fade", 1320.00, "m9_bayonet_marble_fade"),
            ("★ Skeleton Knife | Fade", 1400.00, "skeleton_knife_fade"),
            ("★ Karambit | Gamma Doppler", 1700.00, "karambit_gamma_doppler"),
            ("★ Karambit | Lore", 1800.00, "karambit_lore"),
            ("★ Butterfly Knife | Doppler", 2200.00, "butterfly_doppler"),
            ("★ Specialist Gloves | Crimson Kimono", 2800.00, "specialist_gloves_crimson_kimono"),
            ("★ Sport Gloves | Pandora's Box", 3500.00, "sport_gloves_pandoras_box"),
            ("★ Butterfly Knife | Crimson Web", 4250.00, "butterfly_crimson_web"),
            ("★ Sport Gloves | Hedge Maze", 6500.00, "sport_gloves_hedge_maze"),
            ("★ Karambit | Doppler Sapphire", 8000.00, "karambit_doppler_sapphire"),
        ],
    ),
    dict(
        key="cs2_million", name="CS2: Коллекция миллионера", price=300_000, rtp=0.95, hue=45, real=True, rarity_rel=RARITY_REL,
        rate=100, dir="cs2", image="/web/cases/cs2_million.webp",
        desc="Легенды CS2: AWP Dragon Lore Factory New, Gungnir, M4A4 Howl, Medusa и Gold Arabesque.",
        items=[
            ("M4A1-S | Knight", 1100.00, "m4a1s_knight"),
            ("M4A1-S | Welcome to the Jungle", 1200.00, "m4a1s_welcome_to_the_jungle"),
            ("AWP | The Prince", 1500.00, "awp_the_prince"),
            ("AK-47 | Gold Arabesque", 2000.00, "ak47_gold_arabesque"),
            ("AWP | Medusa", 2900.00, "awp_medusa"),
            ("M4A4 | Howl", 3931.00, "m4a4_howl"),
            ("AWP | Gungnir", 6074.00, "awp_gungnir"),
            ("AWP | Dragon Lore (Factory New)", 9140.00, "awp_dragon_lore"),
        ],
    ),
]

NEW_CASES = NEW_DOTA_CASES + NEW_CS2_CASES
