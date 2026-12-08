import json
import math
import datetime
import calendar
from itertools import combinations

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Berlin")
except Exception:  # z.B. unter Windows ohne "pip install tzdata" -> dann UTC
    TZ = datetime.timezone.utc

"""
Alle Quoten (winrate, percent_*, *_share, kill_participation, ...) sind Anteile von 0 bis 1.
Alle Zeiten (time_played, time_dead, ...) sind in Sekunden. *_parts enthaelt zusaetzlich Tage/Stunden/Minuten.
Alle Champion-, Item- und Ban-IDs sind rohe Riot-IDs (Namen/Bilder kommen im Frontend aus Data Dragon).
"""

# ---------------------------------------------------------------- Einstellungen
MIN_GAMES_FOR_WINRATE = 5      # ab so vielen Games zaehlt ein Champion/Monat/Mitspieler bei "beste/schlechteste Winrate"
MIN_GAMES_FOR_ITEM = 10        # dasselbe fuer Items
MIN_GAMES_MATE = 3             # Mitspieler mit weniger Games zusammen werden nicht ausgegeben (ausser sie stehen in der Liste)
TOP_N_MATES = 20               # maximal so viele unbekannte Mitspieler pro Liste
ROLLING_WINDOW = 20            # Fenstergroesse fuer den Winrate-/KDA-Verlauf
REMAKE_MAX_SECONDS = 300       # kuerzere Games gelten als Remake und werden ignoriert

# ---------------------------------------------------------------- Beschriftungen
MONTH_NAMES = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
               "September", "Oktober", "November", "Dezember"]
WEEKDAY_NAMES = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
ROLE_LABELS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "ADC", "UTILITY": "Support"}
PING_LABELS = {
    "basicPings": "Normaler Ping",
    "allInPings": "All In",
    "assistMePings": "Assist Me",
    "commandPings": "Command",
    "dangerPings": "Danger",
    "enemyMissingPings": "Enemy Missing",
    "enemyVisionPings": "Enemy Vision",
    "getBackPings": "Get Back",
    "holdPings": "Hold",
    "needVisionPings": "Need Vision",
    "onMyWayPings": "On My Way",
    "pushPings": "Push",
    "retreatPings": "Retreat",
    "visionClearedPings": "Vision Cleared",
}
PING_FIELDS = list(PING_LABELS.keys())
SPELL_FIELDS = ["spell1Casts", "spell2Casts", "spell3Casts", "spell4Casts"]
SPELL_LABELS = ["Q", "W", "E", "R"]
OBJECTIVE_LABELS = {
    "champion": "First Blood / Champion-Kills",
    "tower": "Türme",
    "inhibitor": "Inhibitoren",
    "dragon": "Drachen",
    "baron": "Baron",
    "riftHerald": "Herold",
    "horde": "Larven",
}
DURATION_BUCKETS = [
    ("unter 20 Min.", 0, 1200),
    ("20-30 Min.", 1200, 1800),
    ("30-40 Min.", 1800, 2400),
    ("über 40 Min.", 2400, None),
]
# Stats, die mit dem Durchschnitt der anderen 9 Spieler im Match verglichen werden
COMPARE_STATS = {
    "kills": lambda p: v(p, "kills"),
    "deaths": lambda p: v(p, "deaths"),
    "assists": lambda p: v(p, "assists"),
    "damage": lambda p: v(p, "totalDamageDealtToChampions"),
    "damage_taken": lambda p: v(p, "totalDamageTaken"),
    "gold": lambda p: v(p, "goldEarned"),
    "cs": lambda p: get_cs(p),
    "vision_score": lambda p: v(p, "visionScore"),
    "wards_placed": lambda p: v(p, "wardsPlaced"),
    "pings": lambda p: get_pings(p),
}
# Stats, bei denen der Rang im eigenen Team (1-5) gezaehlt wird (1 = hoechster Wert)
RANK_STATS = ["damage", "damage_taken", "gold", "vision_score", "kills", "assists", "deaths"]


# ================================================================ Hilfsfunktionen
def read_json(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def v(player, key):
    """Zahlenwert eines Feldes, 0 falls es fehlt oder None ist."""
    return player.get(key) or 0


def safe_div(a, b):
    return a / b if b else 0


def calc_kda(kills, deaths, assists):
    return (kills + assists) / max(deaths, 1)


def percent_change(new, old):
    return (new - old) / old if old else None


def split_duration(seconds):
    seconds = int(round(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    return {"days": days, "hours": hours, "minutes": minutes, "seconds": secs,
            "total_hours": round(seconds / 3600, 2)}


def nice_max(value):
    if value <= 10:
        return 10
    magnitude = 10 ** (len(str(int(value))) - 1)
    return int(math.ceil(value * 2 / magnitude) * magnitude)


def clean_json(obj):
    """Entfernt alle privaten Hilfsfelder (Key beginnt mit "_") und rundet Kommazahlen."""
    if isinstance(obj, dict):
        return {str(k): clean_json(val) for k, val in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, (list, tuple)):
        return [clean_json(val) for val in obj]
    if isinstance(obj, float):
        return round(obj, 4)
    return obj


def get_path(data, path):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def find_by_id(lst, id):
    for e in lst:
        if e["id"] == id:
            return e
    return None


def pick_extreme(entries, key, highest=True, min_games=MIN_GAMES_FOR_WINRATE):
    eligible = [e for e in entries if e["am_games"] >= min_games] or [e for e in entries if e["am_games"] > 0]
    if not eligible:
        return None
    return max(eligible, key=key) if highest else min(eligible, key=key)


def get_cs(p):
    return v(p, "totalMinionsKilled") + v(p, "totalAllyJungleMinionsKilled") + v(p, "totalEnemyJungleMinionsKilled")


def get_pings(p):
    return sum(v(p, f) for f in PING_FIELDS)


# ================================================================ Zeit
def get_local_start(match):
    return datetime.datetime.fromtimestamp(match["startTime"] / 1000, tz=TZ)


def get_date(match):
    return get_local_start(match).strftime("%Y-%m-%d")


def is_in_year(match, year):
    return get_local_start(match).year == year


# ================================================================ Match / Team
def is_remake(match):
    if match.get("gameduration", 0) < REMAKE_MAX_SECONDS:
        return True
    return any(p.get("gameEndedInEarlySurrender") for p in match.get("matchParticipants", []))


def is_valid_match(match):
    """Nur 5v5-Matches mit genau einem Siegerteam (kein Arena, keine kaputten Daten)."""
    parts = match.get("matchParticipants", [])
    if len(parts) != 10 or len(match.get("teams", [])) != 2:
        return False
    return sum(1 for p in parts if p["won"]) == 5


def find_player_in_match(match, puuid):
    for player in match["matchParticipants"]:
        if player["puuid"] == puuid:
            return player
    return None


def get_team_infos(match, winner):
    for team in match["teams"]:
        if team["winner"] == winner:
            return team
    return None


def get_team_players(match, participant):
    """(eigenes Team inkl. Spieler selbst, gegnerisches Team). Teams werden ueber 'won' getrennt."""
    team = [p for p in match["matchParticipants"] if p["won"] == participant["won"]]
    enemy = [p for p in match["matchParticipants"] if p["won"] != participant["won"]]
    return team, enemy


def get_position(match, participant):
    """actualPosition, aber mit korrigiertem Support: Im Datensatz steht der Support als BOTTOM.
    Haben zwei Spieler im Team BOTTOM, ist der mit weniger CS der Support (UTILITY)."""
    pos = participant.get("actualPosition")
    if pos != "BOTTOM":
        return pos
    team, _ = get_team_players(match, participant)
    bottoms = [p for p in team if p.get("actualPosition") == "BOTTOM"]
    if len(bottoms) == 2:
        support = min(bottoms, key=lambda p: v(p, "totalMinionsKilled"))
        if support["puuid"] == participant["puuid"]:
            return "UTILITY"
    return pos


# ================================================================ Records / Game-Zusammenfassungen
def create_record():
    return {"value": 0, "matchID": None, "championId": None, "date": None, "won": None}


def update_record(record, value, match, participant, lowest=False):
    if record["matchID"] is None or (value < record["value"] if lowest else value > record["value"]):
        record["value"] = value
        record["matchID"] = match["matchID"]
        record["championId"] = participant["championId"]
        record["date"] = get_date(match)
        record["won"] = participant["won"]


def create_game_summary(match, participant):
    k, d, a = v(participant, "kills"), v(participant, "deaths"), v(participant, "assists")
    start = get_local_start(match)
    return {
        "matchID": match["matchID"],
        "timestamp": match["startTime"],
        "date": start.strftime("%Y-%m-%d"),
        "time": start.strftime("%H:%M"),
        "championId": participant["championId"],
        "position": get_position(match, participant),
        "won": participant["won"],
        "kills": k,
        "deaths": d,
        "assists": a,
        "kda": calc_kda(k, d, a),
        "damage": v(participant, "totalDamageDealtToChampions"),
        "duration": match["gameduration"],
    }


def create_extremes():
    """Felder fuer bestes/schlechtestes Game (best_game = hoechstes KDA bei mind. 10 Kills+Assists)."""
    return {"best_game": None, "worst_game": None,
            "_best_key": None, "_best_any": None, "_best_any_key": None, "_worst_key": None}


def update_extremes(holder, s):
    key_best = (s["kda"], s["kills"])
    if s["kills"] + s["assists"] >= 10 and (holder["best_game"] is None or key_best > holder["_best_key"]):
        holder["best_game"] = s
        holder["_best_key"] = key_best
    if holder["_best_any"] is None or key_best > holder["_best_any_key"]:
        holder["_best_any"] = s
        holder["_best_any_key"] = key_best
    key_worst = (s["deaths"], -s["kda"])
    if holder["worst_game"] is None or key_worst > holder["_worst_key"]:
        holder["worst_game"] = s
        holder["_worst_key"] = key_worst


def finalize_extremes(holder):
    if holder["best_game"] is None:
        holder["best_game"] = holder["_best_any"]


def find_longest_streak(games, want_won):
    """games: nach Zeit sortierte Liste mit 'won' und 'date'."""
    best = {"length": 0, "start_date": None, "end_date": None}
    current = 0
    start = None
    for g in games:
        if g["won"] == want_won:
            if current == 0:
                start = g["date"]
            current += 1
            if current > best["length"]:
                best = {"length": current, "start_date": start, "end_date": g["date"]}
        else:
            current = 0
    return best


# ================================================================ INTRO
"""
Titelkarte mit Name und Zeitraum (aus startTime)
Gesamtzahl Games als hochzählender Zähler
Gesamtspielzeit (Summe timePlayed), umgerechnet in Tage und Stunden
"""
def create_intro_json(year, name=None, puuid=None):
    return {
        "year": year,
        "name": name,
        "puuid": puuid,
        "am_games": 0,
        "am_wins": 0,
        "am_losses": 0,
        "winrate": 0,
        "am_remakes": 0,
        "time_played": 0,
        "time_played_parts": None,
        "time_dead": 0,
        "time_dead_parts": None,
        "percent_dead": 0,
        "avg_game_duration": 0,
        "first_game": None,
        "last_game": None,
        "longest_game": create_record(),
        "shortest_game": create_record()
    }
def update_intro_json(match, player, intro):
    intro["am_games"] = intro["am_games"] + 1
    if player["won"]:
        intro["am_wins"] += 1
    else:
        intro["am_losses"] += 1
    intro["time_played"] = intro["time_played"] + match["gameduration"]
    intro["time_dead"] = intro["time_dead"] + v(player, "totalTimeSpentDead")
    update_record(intro["longest_game"], match["gameduration"], match, player)
    update_record(intro["shortest_game"], match["gameduration"], match, player, lowest=True)
    summary = create_game_summary(match, player)
    if intro["first_game"] is None or summary["timestamp"] < intro["first_game"]["timestamp"]:
        intro["first_game"] = summary
    if intro["last_game"] is None or summary["timestamp"] > intro["last_game"]["timestamp"]:
        intro["last_game"] = summary
    return intro
def finalize_intro_json(intro):
    intro["winrate"] = safe_div(intro["am_wins"], intro["am_games"])
    intro["percent_dead"] = safe_div(intro["time_dead"], intro["time_played"])
    intro["avg_game_duration"] = safe_div(intro["time_played"], intro["am_games"])
    intro["time_played_parts"] = split_duration(intro["time_played"])
    intro["time_dead_parts"] = split_duration(intro["time_dead"])
    return intro


# ================================================================ CHAMPIONS
"""
Podium mit den drei meistgespielten Champions (championId)
Pro Champion: Games, Winrate, KDA, Ø Schaden, bester Game
Anteil des Top-Champions an allen Games
Anzahl verschiedener Champions
Champion mit der höchsten Winrate (Mindestanzahl Games)
Champion mit der niedrigsten Winrate
Meistgebannte Champions (aus teams[].bans)
Lane-Gegner: meistgespielter Gegner, Nemesis, Lieblingsgegner
"""
def create_champions_json():
    return {
        "am_different_champs": 0,
        "most_played_id": -1,
        "top_champion_percent": 0,
        "highest_winrate_id": -1,
        "highest_winrate": -1,
        "lowest_winrate_id": -1,
        "lowest_winrate": -1,
        "top3": [],
        "bans": [],
        "bans_against": [],
        "opponents": [],
        "most_played_against_id": -1,
        "nemesis_id": -1,
        "nemesis_winrate": -1,
        "favorite_victim_id": -1,
        "favorite_victim_winrate": -1,
        "champions": []
    }
def create_single_champion_json(id):
    return {
        "id": id,
        "am_games": 0,
        "percent_games": 0.0,
        "am_wins": 0,
        "am_losses": 0,
        "winrate": 0,
        "time_played": 0,
        "time_dead": 0,
        "kills": 0,
        "assists": 0,
        "deaths": 0,
        "damage": 0,
        "pentakills": 0,
        "kda": 0,
        "avg_kills": 0,
        "avg_deaths": 0,
        "avg_assists": 0,
        "avg_damage": 0,
        "best_game": None,
        "main_position": None,
        "top_items": [],
        "_best_key": None,
        "_items": {},
        "_roles": {}
    }
def add_to_counter_list(lst, id, key="am"):
    entry = find_by_id(lst, id)
    if entry is None:
        lst.append({"id": id, key: 1})
    else:
        entry[key] += 1
def update_champions_json(match, participant, team_infos, champs_json):

    champ_id = participant["championId"]
    champ = find_by_id(champs_json["champions"], champ_id)

    if champ is None:
        champ = create_single_champion_json(champ_id)
        champs_json["champions"].append(champ)
        champs_json["am_different_champs"] += 1

    champ["am_games"] += 1
    if participant["won"]:
        champ["am_wins"] += 1
    else:
        champ["am_losses"] += 1

    champ["time_played"] += match["gameduration"]
    champ["time_dead"] += v(participant, "totalTimeSpentDead")
    champ["kills"] += v(participant, "kills")
    champ["assists"] += v(participant, "assists")
    champ["deaths"] += v(participant, "deaths")
    champ["damage"] += v(participant, "totalDamageDealtToChampions")
    champ["pentakills"] += v(participant, "pentaKills")

    summary = create_game_summary(match, participant)
    key = (summary["kda"], summary["kills"])
    if champ["_best_key"] is None or key > champ["_best_key"]:
        champ["_best_key"] = key
        champ["best_game"] = summary

    role = get_position(match, participant)
    if role in ROLES:
        champ["_roles"][role] = champ["_roles"].get(role, 0) + 1

    for item in {v(participant, "item%d" % i) for i in range(6)}:
        if item:
            entry = champ["_items"].setdefault(item, 0)
            champ["_items"][item] = entry + 1

    for ban in team_infos["bans"]:
        if ban == -1:  # kein Ban gesetzt
            continue
        add_to_counter_list(champs_json["bans"], ban)

    enemy_team = get_team_infos(match, not participant["won"])
    if enemy_team is not None:
        for ban in enemy_team["bans"]:
            if ban == -1:
                continue
            add_to_counter_list(champs_json["bans_against"], ban)

    # Lane-Gegner = Spieler im gegnerischen Team auf derselben Position
    if role in ROLES:
        _, enemy = get_team_players(match, participant)
        opponent = next((e for e in enemy if get_position(match, e) == role), None)
        if opponent is not None:
            o = find_by_id(champs_json["opponents"], opponent["championId"])
            if o is None:
                o = {"id": opponent["championId"], "am_games": 0, "am_wins": 0, "winrate": 0}
                champs_json["opponents"].append(o)
            o["am_games"] += 1
            if participant["won"]:
                o["am_wins"] += 1

    return champs_json
def finalize_champions_json(intro_json, champs_json):
    champions = champs_json["champions"]
    for champ in champions:
        games = champ["am_games"]
        champ["percent_games"] = safe_div(games, intro_json["am_games"])
        champ["winrate"] = safe_div(champ["am_wins"], games)
        champ["kda"] = calc_kda(champ["kills"], champ["deaths"], champ["assists"])
        champ["avg_kills"] = safe_div(champ["kills"], games)
        champ["avg_deaths"] = safe_div(champ["deaths"], games)
        champ["avg_assists"] = safe_div(champ["assists"], games)
        champ["avg_damage"] = safe_div(champ["damage"], games)
        if champ["_roles"]:
            champ["main_position"] = max(champ["_roles"].items(), key=lambda kv: kv[1])[0]
        items = sorted(champ["_items"].items(), key=lambda kv: (-kv[1], kv[0]))[:6]
        champ["top_items"] = [{"id": i, "am_games": n, "percent_games": safe_div(n, games)} for i, n in items]

    champions.sort(key=lambda c: (-c["am_games"], c["id"]))
    champs_json["top3"] = champions[:3]
    if champions:
        champs_json["most_played_id"] = champions[0]["id"]
        champs_json["top_champion_percent"] = champions[0]["percent_games"]

    best = pick_extreme(champions, key=lambda c: (c["winrate"], c["am_games"]), highest=True)
    worst = pick_extreme(champions, key=lambda c: (c["winrate"], -c["am_games"]), highest=False)
    if best is not None:
        champs_json["highest_winrate_id"] = best["id"]
        champs_json["highest_winrate"] = best["winrate"]
    if worst is not None:
        champs_json["lowest_winrate_id"] = worst["id"]
        champs_json["lowest_winrate"] = worst["winrate"]

    champs_json["bans"].sort(key=lambda b: (-b["am"], b["id"]))
    champs_json["bans_against"].sort(key=lambda b: (-b["am"], b["id"]))

    opponents = champs_json["opponents"]
    for o in opponents:
        o["winrate"] = safe_div(o["am_wins"], o["am_games"])
    opponents.sort(key=lambda o: (-o["am_games"], o["id"]))
    if opponents:
        champs_json["most_played_against_id"] = opponents[0]["id"]
    nemesis = pick_extreme(opponents, key=lambda o: (o["winrate"], -o["am_games"]), highest=False)
    victim = pick_extreme(opponents, key=lambda o: (o["winrate"], o["am_games"]), highest=True)
    if nemesis is not None:
        champs_json["nemesis_id"] = nemesis["id"]
        champs_json["nemesis_winrate"] = nemesis["winrate"]
    if victim is not None:
        champs_json["favorite_victim_id"] = victim["id"]
        champs_json["favorite_victim_winrate"] = victim["winrate"]
    return champs_json


# ================================================================ MONATE
"""
Pro Monat (Button): Matches, KDA, Spielzeit, Zeit im Todesbildschirm
Zusätzlich: Winrate, Top-Champions, Rolle, Schaden, CS, Vision, Pings, bestes/schlechtestes Game,
Streaks, aktivster Tag, Kalender-Heatmap, Vergleich zum Vormonat
"""
def create_months_json(year):
    return {
        "year": year,
        "months_played": 0,
        "most_active_month": None,
        "least_active_month": None,
        "best_month": None,
        "worst_month": None,
        "months": [create_single_month_json(m) for m in range(1, 13)]
    }
def create_single_month_json(month):
    return {
        "month": month,
        "name": MONTH_NAMES[month - 1],
        "am_games": 0,
        "am_wins": 0,
        "am_losses": 0,
        "winrate": 0,
        "time_played": 0,
        "time_played_parts": None,
        "time_dead": 0,
        "time_dead_parts": None,
        "percent_dead": 0,
        "kills": 0,
        "deaths": 0,
        "assists": 0,
        "kda": 0,
        "avg_kills": 0,
        "avg_deaths": 0,
        "avg_assists": 0,
        "damage": 0,
        "avg_damage": 0,
        "damage_per_min": 0,
        "cs": 0,
        "cs_per_min": 0,
        "gold": 0,
        "gold_per_min": 0,
        "vision_score": 0,
        "vision_per_min": 0,
        "pings": 0,
        "avg_pings": 0,
        "most_played_champion": None,
        "top_champions": [],
        "most_played_role": None,
        "longest_win_streak": None,
        "longest_loss_streak": None,
        "most_active_day": None,
        "days": [],
        "change_to_previous": None,
        **create_extremes(),
        "_champs": {},
        "_roles": {},
        "_games": [],
        "_days": {}
    }
def update_months_json(match, participant, team_infos, months_json):
    start = get_local_start(match)
    m = months_json["months"][start.month - 1]
    won = participant["won"]
    k, d, a = v(participant, "kills"), v(participant, "deaths"), v(participant, "assists")

    m["am_games"] += 1
    if won:
        m["am_wins"] += 1
    else:
        m["am_losses"] += 1
    m["time_played"] += match["gameduration"]
    m["time_dead"] += v(participant, "totalTimeSpentDead")
    m["kills"] += k
    m["deaths"] += d
    m["assists"] += a
    m["damage"] += v(participant, "totalDamageDealtToChampions")
    m["cs"] += get_cs(participant)
    m["gold"] += v(participant, "goldEarned")
    m["vision_score"] += v(participant, "visionScore")
    m["pings"] += get_pings(participant)

    cid = participant["championId"]
    m["_champs"][cid] = m["_champs"].get(cid, 0) + 1
    role = get_position(match, participant)
    if role in ROLES:
        m["_roles"][role] = m["_roles"].get(role, 0) + 1

    summary = create_game_summary(match, participant)
    update_extremes(m, summary)
    m["_games"].append({"timestamp": summary["timestamp"], "date": summary["date"], "won": won})
    day = m["_days"].setdefault(summary["date"], {"am_games": 0, "am_wins": 0})
    day["am_games"] += 1
    if won:
        day["am_wins"] += 1
    return months_json
def finalize_months_json(months_json):
    year = months_json["year"]
    months = months_json["months"]
    for i, m in enumerate(months):
        games = m["am_games"]
        minutes = m["time_played"] / 60
        m["winrate"] = safe_div(m["am_wins"], games)
        m["time_played_parts"] = split_duration(m["time_played"])
        m["time_dead_parts"] = split_duration(m["time_dead"])
        m["percent_dead"] = safe_div(m["time_dead"], m["time_played"])
        m["kda"] = calc_kda(m["kills"], m["deaths"], m["assists"])
        m["avg_kills"] = safe_div(m["kills"], games)
        m["avg_deaths"] = safe_div(m["deaths"], games)
        m["avg_assists"] = safe_div(m["assists"], games)
        m["avg_damage"] = safe_div(m["damage"], games)
        m["damage_per_min"] = safe_div(m["damage"], minutes)
        m["cs_per_min"] = safe_div(m["cs"], minutes)
        m["gold_per_min"] = safe_div(m["gold"], minutes)
        m["vision_per_min"] = safe_div(m["vision_score"], minutes)
        m["avg_pings"] = safe_div(m["pings"], games)

        champs = sorted(m["_champs"].items(), key=lambda kv: (-kv[1], kv[0]))
        m["top_champions"] = [{"id": cid, "am_games": n, "percent_games": safe_div(n, games)} for cid, n in champs[:3]]
        m["most_played_champion"] = m["top_champions"][0] if m["top_champions"] else None
        if m["_roles"]:
            m["most_played_role"] = max(m["_roles"].items(), key=lambda kv: kv[1])[0]

        finalize_extremes(m)
        ordered = sorted(m["_games"], key=lambda g: g["timestamp"])
        if ordered:
            m["longest_win_streak"] = find_longest_streak(ordered, True)
            m["longest_loss_streak"] = find_longest_streak(ordered, False)

        # Kalender: alle Tage des Monats, auch ohne Games
        days_in_month = calendar.monthrange(year, m["month"])[1]
        m["days"] = []
        for day_nr in range(1, days_in_month + 1):
            date = "%04d-%02d-%02d" % (year, m["month"], day_nr)
            entry = m["_days"].get(date, {"am_games": 0, "am_wins": 0})
            m["days"].append({"date": date, "am_games": entry["am_games"], "am_wins": entry["am_wins"]})
        if m["_days"]:
            top_day = max(m["_days"].items(), key=lambda kv: (kv[1]["am_games"], kv[0]))
            m["most_active_day"] = {"date": top_day[0], "am_games": top_day[1]["am_games"]}

        if i > 0:
            prev = months[i - 1]
            if prev["am_games"] > 0 and games > 0:
                m["change_to_previous"] = {
                    "games_percent": percent_change(games, prev["am_games"]),
                    "time_played_percent": percent_change(m["time_played"], prev["time_played"]),
                    "winrate_diff": m["winrate"] - prev["winrate"],
                    "kda_diff": m["kda"] - prev["kda"],
                }

    played = [m for m in months if m["am_games"] > 0]
    months_json["months_played"] = len(played)
    if played:
        most = max(played, key=lambda m: (m["am_games"], -m["month"]))
        least = min(played, key=lambda m: (m["am_games"], m["month"]))
        months_json["most_active_month"] = {"month": most["month"], "name": most["name"], "am_games": most["am_games"]}
        months_json["least_active_month"] = {"month": least["month"], "name": least["name"], "am_games": least["am_games"]}
        eligible = [m for m in played if m["am_games"] >= MIN_GAMES_FOR_WINRATE] or played
        best = max(eligible, key=lambda m: (m["winrate"], m["am_games"]))
        worst = min(eligible, key=lambda m: (m["winrate"], -m["am_games"]))
        months_json["best_month"] = {"month": best["month"], "name": best["name"], "winrate": best["winrate"]}
        months_json["worst_month"] = {"month": worst["month"], "name": worst["name"], "winrate": worst["winrate"]}
    return months_json


# ================================================================ OVERALL
"""
Graph der Games pro Tag/Woche, KDA, Spielzeit, Zeit im Todesbildschirm
Zusätzlich: Wochentage, Uhrzeiten, Heatmap, Dauer-Winrate, Verlauf, Streaks, Pausen, Surrenders, Patches, Modi
"""
def create_overall_json():
    return {
        "am_games": 0,
        "am_wins": 0,
        "am_losses": 0,
        "winrate": 0,
        "time_played": 0,
        "time_played_parts": None,
        "time_dead": 0,
        "time_dead_parts": None,
        "percent_dead": 0,
        "avg_game_duration": 0,
        "kills": 0,
        "deaths": 0,
        "assists": 0,
        "kda": 0,
        "avg_kills": 0,
        "avg_deaths": 0,
        "avg_assists": 0,
        "active_days": 0,
        "avg_games_per_active_day": 0,
        "most_active_day": None,
        "longest_pause": None,
        "longest_day_streak": None,
        "longest_win_streak": None,
        "longest_loss_streak": None,
        "games_per_day": [],
        "games_per_week": [],
        "time_played_cumulative": [],
        "rolling_window": ROLLING_WINDOW,
        "rolling": [],
        "games_by_weekday": [{"weekday": i, "name": WEEKDAY_NAMES[i], "am_games": 0, "am_wins": 0, "winrate": 0} for i in range(7)],
        "games_by_hour": [{"hour": h, "am_games": 0, "am_wins": 0, "winrate": 0} for h in range(24)],
        "heatmap": [[0] * 24 for _ in range(7)],
        "most_active_weekday": None,
        "most_active_hour": None,
        "am_night_games": 0,
        "am_morning_games": 0,
        "winrate_by_duration": [{"label": label, "min_seconds": lo, "max_seconds": hi, "am_games": 0, "am_wins": 0, "winrate": 0}
                                for label, lo, hi in DURATION_BUCKETS],
        "surrenders": {"am_games": 0, "am_wins": 0, "am_losses": 0},
        "patches": [],
        "game_modes": [],
        "_days": {},
        "_games": [],
        "_patches": {},
        "_modes": {}
    }
def update_overall_json(match, participant, team_infos, overall):
    start = get_local_start(match)
    won = participant["won"]
    k, d, a = v(participant, "kills"), v(participant, "deaths"), v(participant, "assists")
    duration = match["gameduration"]
    date = start.strftime("%Y-%m-%d")

    overall["am_games"] += 1
    if won:
        overall["am_wins"] += 1
    else:
        overall["am_losses"] += 1
    overall["time_played"] += duration
    overall["time_dead"] += v(participant, "totalTimeSpentDead")
    overall["kills"] += k
    overall["deaths"] += d
    overall["assists"] += a

    day = overall["_days"].setdefault(date, {"am_games": 0, "am_wins": 0, "time_played": 0})
    day["am_games"] += 1
    day["time_played"] += duration
    if won:
        day["am_wins"] += 1

    weekday = overall["games_by_weekday"][start.weekday()]
    weekday["am_games"] += 1
    hour = overall["games_by_hour"][start.hour]
    hour["am_games"] += 1
    if won:
        weekday["am_wins"] += 1
        hour["am_wins"] += 1
    overall["heatmap"][start.weekday()][start.hour] += 1
    if start.hour < 6:
        overall["am_night_games"] += 1
    elif start.hour < 10:
        overall["am_morning_games"] += 1

    for bucket in overall["winrate_by_duration"]:
        if duration >= bucket["min_seconds"] and (bucket["max_seconds"] is None or duration < bucket["max_seconds"]):
            bucket["am_games"] += 1
            if won:
                bucket["am_wins"] += 1
            break

    if participant.get("gameEndedInSurrender"):
        overall["surrenders"]["am_games"] += 1
        if won:
            overall["surrenders"]["am_wins"] += 1
        else:
            overall["surrenders"]["am_losses"] += 1

    patch = ".".join(str(match.get("gameVersion", "?")).split(".")[:2])
    p = overall["_patches"].setdefault(patch, [0, 0])
    p[0] += 1
    mode = match.get("gameMode", "?")
    mo = overall["_modes"].setdefault(mode, [0, 0])
    mo[0] += 1
    if won:
        p[1] += 1
        mo[1] += 1

    overall["_games"].append({"timestamp": match["startTime"], "date": date, "won": won,
                              "kills": k, "deaths": d, "assists": a})
    return overall
def finalize_overall_json(overall):
    games = overall["am_games"]
    overall["winrate"] = safe_div(overall["am_wins"], games)
    overall["time_played_parts"] = split_duration(overall["time_played"])
    overall["time_dead_parts"] = split_duration(overall["time_dead"])
    overall["percent_dead"] = safe_div(overall["time_dead"], overall["time_played"])
    overall["avg_game_duration"] = safe_div(overall["time_played"], games)
    overall["kda"] = calc_kda(overall["kills"], overall["deaths"], overall["assists"])
    overall["avg_kills"] = safe_div(overall["kills"], games)
    overall["avg_deaths"] = safe_div(overall["deaths"], games)
    overall["avg_assists"] = safe_div(overall["assists"], games)

    # Tage und Wochen
    days = overall["_days"]
    dates = sorted(days.keys())
    overall["active_days"] = len(dates)
    overall["avg_games_per_active_day"] = safe_div(games, len(dates))
    overall["games_per_day"] = [{"date": dt, "am_games": days[dt]["am_games"], "am_wins": days[dt]["am_wins"],
                                 "winrate": safe_div(days[dt]["am_wins"], days[dt]["am_games"]),
                                 "time_played": days[dt]["time_played"]} for dt in dates]
    if dates:
        top = max(dates, key=lambda dt: (days[dt]["am_games"], dt))
        overall["most_active_day"] = {"date": top, "am_games": days[top]["am_games"]}

    weeks = {}
    for dt in dates:
        date_obj = datetime.date.fromisoformat(dt)
        iso = date_obj.isocalendar()
        key = "%04d-W%02d" % (iso[0], iso[1])
        w = weeks.setdefault(key, {"week": key, "start_date": (date_obj - datetime.timedelta(days=date_obj.weekday())).isoformat(),
                                   "am_games": 0, "am_wins": 0, "winrate": 0, "time_played": 0})
        w["am_games"] += days[dt]["am_games"]
        w["am_wins"] += days[dt]["am_wins"]
        w["time_played"] += days[dt]["time_played"]
    overall["games_per_week"] = sorted(weeks.values(), key=lambda w: w["start_date"])
    for w in overall["games_per_week"]:
        w["winrate"] = safe_div(w["am_wins"], w["am_games"])

    cumulative = 0
    overall["time_played_cumulative"] = []
    for dt in dates:
        cumulative += days[dt]["time_played"]
        overall["time_played_cumulative"].append({"date": dt, "time_played": cumulative})

    # laengste Pause und laengste Tages-Serie
    longest_pause = {"days": 0, "from": None, "to": None}
    longest_streak = {"length": 0, "start_date": None, "end_date": None}
    streak_start = None
    streak_len = 0
    prev = None
    for dt in dates:
        cur = datetime.date.fromisoformat(dt)
        if prev is not None:
            gap = (cur - prev).days - 1
            if gap > longest_pause["days"]:
                longest_pause = {"days": gap, "from": prev.isoformat(), "to": dt}
        if prev is not None and (cur - prev).days == 1:
            streak_len += 1
        else:
            streak_len = 1
            streak_start = dt
        if streak_len > longest_streak["length"]:
            longest_streak = {"length": streak_len, "start_date": streak_start, "end_date": dt}
        prev = cur
    overall["longest_pause"] = longest_pause
    overall["longest_day_streak"] = longest_streak

    # Streaks und Verlauf
    ordered = sorted(overall["_games"], key=lambda g: g["timestamp"])
    overall["longest_win_streak"] = find_longest_streak(ordered, True)
    overall["longest_loss_streak"] = find_longest_streak(ordered, False)
    overall["rolling"] = []
    for i, g in enumerate(ordered):
        window = ordered[max(0, i - ROLLING_WINDOW + 1): i + 1]
        overall["rolling"].append({
            "game_nr": i + 1,
            "date": g["date"],
            "window": len(window),
            "winrate": safe_div(sum(1 for x in window if x["won"]), len(window)),
            "kda": calc_kda(sum(x["kills"] for x in window), sum(x["deaths"] for x in window), sum(x["assists"] for x in window)),
        })

    # Wochentage, Uhrzeiten, Dauer
    for entry in overall["games_by_weekday"] + overall["games_by_hour"] + overall["winrate_by_duration"]:
        entry["winrate"] = safe_div(entry["am_wins"], entry["am_games"])
    if games:
        wd = max(overall["games_by_weekday"], key=lambda e: (e["am_games"], -e["weekday"]))
        hr = max(overall["games_by_hour"], key=lambda e: (e["am_games"], -e["hour"]))
        overall["most_active_weekday"] = {"weekday": wd["weekday"], "name": wd["name"], "am_games": wd["am_games"]}
        overall["most_active_hour"] = {"hour": hr["hour"], "am_games": hr["am_games"]}

    # Patches und Modi
    def patch_key(patch):
        try:
            major, minor = patch.split(".")
            return int(major), int(minor)
        except ValueError:
            return 0, 0
    overall["patches"] = [{"patch": p, "am_games": n[0], "am_wins": n[1], "winrate": safe_div(n[1], n[0])}
                          for p, n in sorted(overall["_patches"].items(), key=lambda kv: patch_key(kv[0]))]
    overall["game_modes"] = [{"mode": m, "am_games": n[0], "am_wins": n[1], "winrate": safe_div(n[1], n[0])}
                             for m, n in sorted(overall["_modes"].items(), key=lambda kv: -kv[1][0])]
    return overall


# ================================================================ ROLLEN
"""
Verteilung und Winrate pro Rolle, Autofill-Quote, beste Rolle nach KDA/Schaden/Vision
"""
def create_roles_json():
    return {
        "main_role": None,
        "best_role_winrate": None,
        "best_role_kda": None,
        "best_role_damage": None,
        "best_role_vision": None,
        "autofill": {
            "am_games": 0, "am_wins": 0, "winrate": 0, "percent_games": 0,
            "am_games_preferred": 0, "am_wins_preferred": 0, "winrate_preferred": 0,
            "am_games_no_preference": 0
        },
        "roles": [create_single_role_json(r) for r in ROLES]
    }
def create_single_role_json(role):
    return {
        "role": role,
        "label": ROLE_LABELS[role],
        "am_games": 0,
        "percent_games": 0,
        "am_wins": 0,
        "am_losses": 0,
        "winrate": 0,
        "time_played": 0,
        "kills": 0,
        "deaths": 0,
        "assists": 0,
        "kda": 0,
        "damage": 0,
        "avg_damage": 0,
        "damage_per_min": 0,
        "cs": 0,
        "cs_per_min": 0,
        "vision_score": 0,
        "vision_per_min": 0,
        "gold": 0,
        "gold_per_min": 0
    }
def update_roles_json(match, participant, team_infos, roles_json):
    role = get_position(match, participant)
    if role not in ROLES:
        return roles_json
    r = next(x for x in roles_json["roles"] if x["role"] == role)
    won = participant["won"]
    r["am_games"] += 1
    if won:
        r["am_wins"] += 1
    else:
        r["am_losses"] += 1
    r["time_played"] += match["gameduration"]
    r["kills"] += v(participant, "kills")
    r["deaths"] += v(participant, "deaths")
    r["assists"] += v(participant, "assists")
    r["damage"] += v(participant, "totalDamageDealtToChampions")
    r["cs"] += get_cs(participant)
    r["vision_score"] += v(participant, "visionScore")
    r["gold"] += v(participant, "goldEarned")

    preferred = participant.get("preferredPosition")
    auto = roles_json["autofill"]
    if preferred in ROLES:
        if preferred == role:
            auto["am_games_preferred"] += 1
            if won:
                auto["am_wins_preferred"] += 1
        else:
            auto["am_games"] += 1
            if won:
                auto["am_wins"] += 1
    else:
        auto["am_games_no_preference"] += 1
    return roles_json
def finalize_roles_json(roles_json):
    roles = roles_json["roles"]
    total = sum(r["am_games"] for r in roles)
    for r in roles:
        minutes = r["time_played"] / 60
        r["percent_games"] = safe_div(r["am_games"], total)
        r["winrate"] = safe_div(r["am_wins"], r["am_games"])
        r["kda"] = calc_kda(r["kills"], r["deaths"], r["assists"])
        r["avg_damage"] = safe_div(r["damage"], r["am_games"])
        r["damage_per_min"] = safe_div(r["damage"], minutes)
        r["cs_per_min"] = safe_div(r["cs"], minutes)
        r["vision_per_min"] = safe_div(r["vision_score"], minutes)
        r["gold_per_min"] = safe_div(r["gold"], minutes)

    auto = roles_json["autofill"]
    auto["winrate"] = safe_div(auto["am_wins"], auto["am_games"])
    auto["winrate_preferred"] = safe_div(auto["am_wins_preferred"], auto["am_games_preferred"])
    auto["percent_games"] = safe_div(auto["am_games"], auto["am_games"] + auto["am_games_preferred"])

    def role_of(entry):
        return entry["role"] if entry is not None else None
    roles_json["main_role"] = role_of(pick_extreme(roles, key=lambda r: r["am_games"], min_games=1))
    roles_json["best_role_winrate"] = role_of(pick_extreme(roles, key=lambda r: (r["winrate"], r["am_games"])))
    roles_json["best_role_kda"] = role_of(pick_extreme(roles, key=lambda r: r["kda"]))
    roles_json["best_role_damage"] = role_of(pick_extreme(roles, key=lambda r: r["damage_per_min"]))
    roles_json["best_role_vision"] = role_of(pick_extreme(roles, key=lambda r: r["vision_per_min"]))
    return roles_json


# ================================================================ KAMPF
"""
Kills/Deaths/Assists, Multikills, Sprees, First Blood, Schaden, Tank, Heilung, CC
"""
def create_combat_json():
    return {
        "am_games": 0,
        "time_played": 0,
        "kills": 0, "deaths": 0, "assists": 0, "kda": 0,
        "avg_kills": 0, "avg_deaths": 0, "avg_assists": 0,
        "kills_per_min": 0, "deaths_per_min": 0, "assists_per_min": 0,
        "team_kills": 0, "team_deaths": 0,
        "kill_participation": 0,
        "death_share": 0,
        "am_deathless_games": 0,
        "am_zero_kill_games": 0,
        "doublekills": 0, "triplekills": 0, "quadrakills": 0, "pentakills": 0, "unrealkills": 0,
        "killing_sprees": 0,
        "first_blood_kills": 0, "first_blood_assists": 0, "first_blood_participation": 0,
        "damage": 0, "avg_damage": 0, "damage_per_min": 0, "team_damage": 0, "damage_share": 0,
        "physical_damage": 0, "magic_damage": 0, "true_damage": 0,
        "physical_damage_percent": 0, "magic_damage_percent": 0, "true_damage_percent": 0,
        "damage_taken": 0, "avg_damage_taken": 0, "team_damage_taken": 0, "damage_taken_share": 0,
        "physical_damage_taken": 0, "magic_damage_taken": 0, "true_damage_taken": 0,
        "physical_damage_taken_percent": 0, "magic_damage_taken_percent": 0, "true_damage_taken_percent": 0,
        "damage_ratio": 0,
        "total_heal": 0, "avg_heal": 0, "heals_on_teammates": 0,
        "time_ccing_others": 0, "total_time_cc_dealt": 0,
        "records": {
            "most_kills": create_record(),
            "most_deaths": create_record(),
            "most_assists": create_record(),
            "most_damage": create_record(),
            "most_damage_taken": create_record(),
            "most_heal": create_record(),
            "largest_multi_kill": create_record(),
            "largest_killing_spree": create_record(),
            "longest_time_spent_living": create_record(),
            "largest_critical_strike": create_record()
        }
    }
def update_combat_json(match, participant, team_infos, c):
    team, _ = get_team_players(match, participant)
    k, d, a = v(participant, "kills"), v(participant, "deaths"), v(participant, "assists")

    c["am_games"] += 1
    c["time_played"] += match["gameduration"]
    c["kills"] += k
    c["deaths"] += d
    c["assists"] += a
    c["team_kills"] += sum(v(p, "kills") for p in team)
    c["team_deaths"] += sum(v(p, "deaths") for p in team)
    if d == 0:
        c["am_deathless_games"] += 1
    if k == 0:
        c["am_zero_kill_games"] += 1

    c["doublekills"] += v(participant, "doubleKills")
    c["triplekills"] += v(participant, "tripleKills")
    c["quadrakills"] += v(participant, "quadraKills")
    c["pentakills"] += v(participant, "pentaKills")
    c["unrealkills"] += v(participant, "unrealKills")
    c["killing_sprees"] += v(participant, "killingSprees")
    c["first_blood_kills"] += 1 if participant.get("firstBloodKill") else 0
    c["first_blood_assists"] += 1 if participant.get("firstBloodAssist") else 0

    dmg = v(participant, "totalDamageDealtToChampions")
    taken = v(participant, "totalDamageTaken")
    c["damage"] += dmg
    c["team_damage"] += sum(v(p, "totalDamageDealtToChampions") for p in team)
    c["physical_damage"] += v(participant, "physicalDamageDealtToChampions")
    c["magic_damage"] += v(participant, "magicDamageDealtToChampions")
    c["true_damage"] += v(participant, "trueDamageDealtToChampions")
    c["damage_taken"] += taken
    c["team_damage_taken"] += sum(v(p, "totalDamageTaken") for p in team)
    c["physical_damage_taken"] += v(participant, "physicalDamageTaken")
    c["magic_damage_taken"] += v(participant, "magicDamageTaken")
    c["true_damage_taken"] += v(participant, "trueDamageTaken")

    c["total_heal"] += v(participant, "totalHeal")
    c["heals_on_teammates"] += v(participant, "totalHealsOnTeammates")
    c["time_ccing_others"] += v(participant, "timeCCingOthers")
    c["total_time_cc_dealt"] += v(participant, "totalTimeCCDealt")

    rec = c["records"]
    update_record(rec["most_kills"], k, match, participant)
    update_record(rec["most_deaths"], d, match, participant)
    update_record(rec["most_assists"], a, match, participant)
    update_record(rec["most_damage"], dmg, match, participant)
    update_record(rec["most_damage_taken"], taken, match, participant)
    update_record(rec["most_heal"], v(participant, "totalHeal"), match, participant)
    update_record(rec["largest_multi_kill"], v(participant, "largestMultiKill"), match, participant)
    update_record(rec["largest_killing_spree"], v(participant, "largestKillingSpree"), match, participant)
    update_record(rec["longest_time_spent_living"], v(participant, "longestTimeSpentLiving"), match, participant)
    update_record(rec["largest_critical_strike"], v(participant, "largestCriticalStrike"), match, participant)
    return c
def finalize_combat_json(c):
    games = c["am_games"]
    minutes = c["time_played"] / 60
    c["kda"] = calc_kda(c["kills"], c["deaths"], c["assists"])
    c["avg_kills"] = safe_div(c["kills"], games)
    c["avg_deaths"] = safe_div(c["deaths"], games)
    c["avg_assists"] = safe_div(c["assists"], games)
    c["kills_per_min"] = safe_div(c["kills"], minutes)
    c["deaths_per_min"] = safe_div(c["deaths"], minutes)
    c["assists_per_min"] = safe_div(c["assists"], minutes)
    c["kill_participation"] = safe_div(c["kills"] + c["assists"], c["team_kills"])
    c["death_share"] = safe_div(c["deaths"], c["team_deaths"])
    c["first_blood_participation"] = safe_div(c["first_blood_kills"] + c["first_blood_assists"], games)

    c["avg_damage"] = safe_div(c["damage"], games)
    c["damage_per_min"] = safe_div(c["damage"], minutes)
    c["damage_share"] = safe_div(c["damage"], c["team_damage"])
    dealt_types = c["physical_damage"] + c["magic_damage"] + c["true_damage"]
    c["physical_damage_percent"] = safe_div(c["physical_damage"], dealt_types)
    c["magic_damage_percent"] = safe_div(c["magic_damage"], dealt_types)
    c["true_damage_percent"] = safe_div(c["true_damage"], dealt_types)
    c["avg_damage_taken"] = safe_div(c["damage_taken"], games)
    c["damage_taken_share"] = safe_div(c["damage_taken"], c["team_damage_taken"])
    taken_types = c["physical_damage_taken"] + c["magic_damage_taken"] + c["true_damage_taken"]
    c["physical_damage_taken_percent"] = safe_div(c["physical_damage_taken"], taken_types)
    c["magic_damage_taken_percent"] = safe_div(c["magic_damage_taken"], taken_types)
    c["true_damage_taken_percent"] = safe_div(c["true_damage_taken"], taken_types)
    c["damage_ratio"] = safe_div(c["damage"], c["damage_taken"])
    c["avg_heal"] = safe_div(c["total_heal"], games)
    return c


# ================================================================ WIRTSCHAFT
"""
Gold, CS, Jungle, Items (Endinventar), Items-Winrate
"""
def create_economy_json():
    return {
        "am_games": 0,
        "time_played": 0,
        "gold_earned": 0, "gold_per_min": 0, "avg_gold": 0, "team_gold": 0, "gold_share": 0,
        "gold_spent": 0,
        "unspent_gold": 0, "avg_unspent_gold": 0,
        "minions": 0, "ally_jungle": 0, "enemy_jungle": 0, "invade_share": 0,
        "cs": 0, "avg_cs": 0, "cs_per_min": 0,
        "items_purchased": 0, "avg_items_purchased": 0,
        "consumables_purchased": 0,
        "am_different_items": 0,
        "top_items": [],
        "best_item": None,
        "worst_item": None,
        "records": {"most_gold": create_record(), "most_cs": create_record()},
        "_items": {}
    }
def update_economy_json(match, participant, team_infos, e):
    team, _ = get_team_players(match, participant)
    gold = v(participant, "goldEarned")
    spent = v(participant, "goldSpent")
    e["am_games"] += 1
    e["time_played"] += match["gameduration"]
    e["gold_earned"] += gold
    e["team_gold"] += sum(v(p, "goldEarned") for p in team)
    e["gold_spent"] += spent
    e["unspent_gold"] += max(0, gold - spent)
    e["minions"] += v(participant, "totalMinionsKilled")
    e["ally_jungle"] += v(participant, "totalAllyJungleMinionsKilled")
    e["enemy_jungle"] += v(participant, "totalEnemyJungleMinionsKilled")
    cs = get_cs(participant)
    e["cs"] += cs
    e["items_purchased"] += v(participant, "itemsPurchased")
    e["consumables_purchased"] += v(participant, "consumablesPurchased")
    update_record(e["records"]["most_gold"], gold, match, participant)
    update_record(e["records"]["most_cs"], cs, match, participant)

    for item in {v(participant, "item%d" % i) for i in range(6)}:  # item6 = Trinket
        if item:
            entry = e["_items"].setdefault(item, [0, 0])
            entry[0] += 1
            if participant["won"]:
                entry[1] += 1
    return e
def finalize_economy_json(e):
    games = e["am_games"]
    minutes = e["time_played"] / 60
    e["gold_per_min"] = safe_div(e["gold_earned"], minutes)
    e["avg_gold"] = safe_div(e["gold_earned"], games)
    e["gold_share"] = safe_div(e["gold_earned"], e["team_gold"])
    e["avg_unspent_gold"] = safe_div(e["unspent_gold"], games)
    e["invade_share"] = safe_div(e["enemy_jungle"], e["ally_jungle"] + e["enemy_jungle"])
    e["avg_cs"] = safe_div(e["cs"], games)
    e["cs_per_min"] = safe_div(e["cs"], minutes)
    e["avg_items_purchased"] = safe_div(e["items_purchased"], games)

    items = [{"id": i, "am_games": n[0], "am_wins": n[1], "winrate": safe_div(n[1], n[0]),
              "percent_games": safe_div(n[0], games)} for i, n in e["_items"].items()]
    items.sort(key=lambda x: (-x["am_games"], x["id"]))
    e["am_different_items"] = len(items)
    e["top_items"] = items[:10]
    e["best_item"] = pick_extreme(items, key=lambda x: (x["winrate"], x["am_games"]), min_games=MIN_GAMES_FOR_ITEM)
    e["worst_item"] = pick_extreme(items, key=lambda x: (x["winrate"], -x["am_games"]), highest=False, min_games=MIN_GAMES_FOR_ITEM)
    return e


# ================================================================ OBJECTIVES
"""
Eigene Türme/Inhibitoren/Drachen/Barone, First Tower, Schaden an Objectives
Team-Objectives: wie oft das Team zuerst dran war und die Winrate dann
"""
def create_objectives_json():
    return {
        "am_games": 0,
        "personal": {
            "turret_kills": 0, "turret_takedowns": 0, "turrets_lost": 0,
            "inhibitor_kills": 0, "inhibitor_takedowns": 0, "inhibitors_lost": 0,
            "dragon_kills": 0, "baron_kills": 0,
            "first_tower_kills": 0, "first_tower_assists": 0,
            "damage_to_turrets": 0, "avg_damage_to_turrets": 0,
            "damage_to_buildings": 0, "avg_damage_to_buildings": 0,
            "damage_to_objectives": 0, "avg_damage_to_objectives": 0
        },
        "team": [],
        "_team": {}
    }
def update_objectives_json(match, participant, team_infos, o):
    o["am_games"] += 1
    p = o["personal"]
    p["turret_kills"] += v(participant, "turretKills")
    p["turret_takedowns"] += v(participant, "turretTakedowns")
    p["turrets_lost"] += v(participant, "turretsLost")
    p["inhibitor_kills"] += v(participant, "inhibitorKills")
    p["inhibitor_takedowns"] += v(participant, "inhibitorTakedowns")
    p["inhibitors_lost"] += v(participant, "inhibitorsLost")
    p["dragon_kills"] += v(participant, "dragonKills")
    p["baron_kills"] += v(participant, "baronKills")
    p["first_tower_kills"] += 1 if participant.get("firstTowerKill") else 0
    p["first_tower_assists"] += 1 if participant.get("firstTowerAssist") else 0
    p["damage_to_turrets"] += v(participant, "damageDealtToTurrets")
    p["damage_to_buildings"] += v(participant, "damageDealtToBuildings")
    p["damage_to_objectives"] += v(participant, "damageDealtToObjectives")

    won = participant["won"]
    enemy_team = get_team_infos(match, not won)
    enemy_kills = {ob["name"]: ob.get("kills", 0) for ob in (enemy_team["objectives"] if enemy_team else [])}
    for ob in team_infos["objectives"]:
        t = o["_team"].setdefault(ob["name"], {
            "name": ob["name"], "label": OBJECTIVE_LABELS.get(ob["name"], ob["name"]),
            "am_games": 0, "kills": 0, "enemy_kills": 0,
            "am_first": 0, "am_first_wins": 0, "first_winrate": 0, "percent_first": 0,
            "am_not_first": 0, "am_not_first_wins": 0, "not_first_winrate": 0,
            "avg_kills": 0, "avg_enemy_kills": 0
        })
        t["am_games"] += 1
        t["kills"] += ob.get("kills", 0)
        t["enemy_kills"] += enemy_kills.get(ob["name"], 0)
        if ob.get("first"):
            t["am_first"] += 1
            if won:
                t["am_first_wins"] += 1
        else:
            t["am_not_first"] += 1
            if won:
                t["am_not_first_wins"] += 1
    return o
def finalize_objectives_json(o):
    games = o["am_games"]
    p = o["personal"]
    p["avg_damage_to_turrets"] = safe_div(p["damage_to_turrets"], games)
    p["avg_damage_to_buildings"] = safe_div(p["damage_to_buildings"], games)
    p["avg_damage_to_objectives"] = safe_div(p["damage_to_objectives"], games)
    order = list(OBJECTIVE_LABELS.keys())
    for t in o["_team"].values():
        t["first_winrate"] = safe_div(t["am_first_wins"], t["am_first"])
        t["not_first_winrate"] = safe_div(t["am_not_first_wins"], t["am_not_first"])
        t["percent_first"] = safe_div(t["am_first"], t["am_games"])
        t["avg_kills"] = safe_div(t["kills"], t["am_games"])
        t["avg_enemy_kills"] = safe_div(t["enemy_kills"], t["am_games"])
    o["team"] = sorted(o["_team"].values(), key=lambda t: order.index(t["name"]) if t["name"] in order else 99)
    return o


# ================================================================ VISION
def create_vision_json():
    return {
        "am_games": 0,
        "time_played": 0,
        "vision_score": 0, "avg_vision_score": 0, "vision_per_min": 0, "team_vision_score": 0, "vision_share": 0,
        "wards_placed": 0, "avg_wards_placed": 0,
        "wards_killed": 0, "avg_wards_killed": 0,
        "detector_wards_placed": 0, "vision_wards_bought": 0, "sight_wards_bought": 0,
        "am_games_without_control_ward": 0,
        "best_vision_game": create_record(),
        "best_vision_day": None,
        "_by_day": {}
    }
def update_vision_json(match, participant, team_infos, vis):
    team, _ = get_team_players(match, participant)
    score = v(participant, "visionScore")
    vis["am_games"] += 1
    vis["time_played"] += match["gameduration"]
    vis["vision_score"] += score
    vis["team_vision_score"] += sum(v(p, "visionScore") for p in team)
    vis["wards_placed"] += v(participant, "wardsPlaced")
    vis["wards_killed"] += v(participant, "wardsKilled")
    vis["detector_wards_placed"] += v(participant, "detectorWardsPlaced")
    vis["vision_wards_bought"] += v(participant, "visionWardsBoughtInGame")
    vis["sight_wards_bought"] += v(participant, "sightWardsBoughtInGame")
    if v(participant, "detectorWardsPlaced") == 0 and v(participant, "visionWardsBoughtInGame") == 0:
        vis["am_games_without_control_ward"] += 1
    update_record(vis["best_vision_game"], score, match, participant)
    day = vis["_by_day"].setdefault(get_date(match), [0, 0])
    day[0] += score
    day[1] += 1
    return vis
def finalize_vision_json(vis):
    games = vis["am_games"]
    vis["avg_vision_score"] = safe_div(vis["vision_score"], games)
    vis["vision_per_min"] = safe_div(vis["vision_score"], vis["time_played"] / 60)
    vis["vision_share"] = safe_div(vis["vision_score"], vis["team_vision_score"])
    vis["avg_wards_placed"] = safe_div(vis["wards_placed"], games)
    vis["avg_wards_killed"] = safe_div(vis["wards_killed"], games)
    if vis["_by_day"]:
        date, data = max(vis["_by_day"].items(), key=lambda kv: (kv[1][0], kv[0]))
        vis["best_vision_day"] = {"date": date, "vision_score": data[0], "am_games": data[1]}
    return vis


# ================================================================ PINGS
def create_pings_json():
    return {
        "am_games": 0,
        "time_played": 0,
        "total": 0,
        "per_game": 0,
        "per_min": 0,
        "favorite_ping": None,
        "by_type": [],
        "record": create_record(),
        "_types": {f: 0 for f in PING_FIELDS}
    }
def update_pings_json(match, participant, team_infos, pings):
    pings["am_games"] += 1
    pings["time_played"] += match["gameduration"]
    total = 0
    for f in PING_FIELDS:
        n = v(participant, f)
        pings["_types"][f] += n
        total += n
    pings["total"] += total
    update_record(pings["record"], total, match, participant)
    return pings
def finalize_pings_json(pings):
    pings["per_game"] = safe_div(pings["total"], pings["am_games"])
    pings["per_min"] = safe_div(pings["total"], pings["time_played"] / 60)
    by_type = [{"type": f, "label": PING_LABELS[f], "am": n, "percent": safe_div(n, pings["total"]),
                "per_game": safe_div(n, pings["am_games"])} for f, n in pings["_types"].items()]
    by_type.sort(key=lambda t: (-t["am"], t["type"]))
    pings["by_type"] = by_type
    if by_type and by_type[0]["am"] > 0:
        pings["favorite_ping"] = {"type": by_type[0]["type"], "label": by_type[0]["label"], "am": by_type[0]["am"]}
    return pings


# ================================================================ SPELLS
def create_spells_json():
    return {
        "am_games": 0,
        "total": 0,
        "spells": [{"key": k, "am": 0, "per_game": 0, "percent": 0} for k in SPELL_LABELS],
        "favorite_spell": None,
        "r_per_game": 0,
        "am_games_without_ult": 0,
        "record_r_casts": create_record()
    }
def update_spells_json(match, participant, team_infos, spells):
    spells["am_games"] += 1
    for i, f in enumerate(SPELL_FIELDS):
        n = v(participant, f)
        spells["spells"][i]["am"] += n
        spells["total"] += n
    ult = v(participant, "spell4Casts")
    if ult == 0:
        spells["am_games_without_ult"] += 1
    update_record(spells["record_r_casts"], ult, match, participant)
    return spells
def finalize_spells_json(spells):
    for s in spells["spells"]:
        s["per_game"] = safe_div(s["am"], spells["am_games"])
        s["percent"] = safe_div(s["am"], spells["total"])
    spells["r_per_game"] = spells["spells"][3]["per_game"]
    if spells["total"] > 0:
        best = max(spells["spells"], key=lambda s: s["am"])
        spells["favorite_spell"] = {"key": best["key"], "am": best["am"]}
    return spells


# ================================================================ MITSPIELER
"""
Meistgespielte Mitspieler und Gegner (puuid), Winrate zusammen/dagegen, beste/schlechteste Partner
"""
def create_mates_json():
    return {
        "teammates": [],
        "players_against": [],
        "best_partner": None,
        "worst_partner": None,
        "_teammates": {},
        "_against": {}
    }
def update_mates_json(match, participant, team_infos, mates_json):
    team, enemy = get_team_players(match, participant)
    won = participant["won"]
    for p in team:
        if p["puuid"] == participant["puuid"]:
            continue
        entry = mates_json["_teammates"].setdefault(p["puuid"], [0, 0])
        entry[0] += 1
        if won:
            entry[1] += 1
    for p in enemy:
        entry = mates_json["_against"].setdefault(p["puuid"], [0, 0])
        entry[0] += 1
        if won:
            entry[1] += 1  # Siege des Spielers selbst
    return mates_json
def finalize_mates_json(mates_json, names):
    def build(store):
        entries = [{"puuid": pu, "name": names.get(pu), "am_games": n[0], "am_wins": n[1],
                    "winrate": safe_div(n[1], n[0])} for pu, n in store.items()]
        known = [e for e in entries if e["puuid"] in names]
        others = sorted([e for e in entries if e["puuid"] not in names and e["am_games"] >= MIN_GAMES_MATE],
                        key=lambda e: (-e["am_games"], e["puuid"]))[:TOP_N_MATES]
        result = known + others
        result.sort(key=lambda e: (-e["am_games"], e["puuid"]))
        return entries, result
    all_mates, mates_json["teammates"] = build(mates_json["_teammates"])
    _, mates_json["players_against"] = build(mates_json["_against"])
    mates_json["best_partner"] = pick_extreme(all_mates, key=lambda e: (e["winrate"], e["am_games"]))
    mates_json["worst_partner"] = pick_extreme(all_mates, key=lambda e: (e["winrate"], -e["am_games"]), highest=False)
    return mates_json


# ================================================================ HIGHLIGHTS
"""
Highlight-Game, Albtraum-Game, Vergleich mit den anderen 9 Spielern, Rang im eigenen Team
"""
def create_highlights_json():
    return {
        "am_games": 0,
        **create_extremes(),
        "compare": {k: {"own_total": 0, "lobby_total": 0, "own_avg": 0, "lobby_avg": 0, "diff": 0, "diff_percent": None}
                    for k in COMPARE_STATS},
        "team_rank": {k: {"am_rank_1": 0, "percent_rank_1": 0, "rank_sum": 0, "avg_rank": 0} for k in RANK_STATS},
    }
def update_highlights_json(match, participant, team_infos, hl):
    hl["am_games"] += 1
    update_extremes(hl, create_game_summary(match, participant))
    team, _ = get_team_players(match, participant)
    others = [p for p in match["matchParticipants"] if p["puuid"] != participant["puuid"]]
    for key, fn in COMPARE_STATS.items():
        c = hl["compare"][key]
        c["own_total"] += fn(participant)
        c["lobby_total"] += safe_div(sum(fn(p) for p in others), len(others))
    for key in RANK_STATS:
        fn = COMPARE_STATS[key]
        own = fn(participant)
        rank = 1 + sum(1 for p in team if fn(p) > own)
        r = hl["team_rank"][key]
        r["rank_sum"] += rank
        if rank == 1:
            r["am_rank_1"] += 1
    return hl
def finalize_highlights_json(hl):
    finalize_extremes(hl)
    games = hl["am_games"]
    for c in hl["compare"].values():
        c["own_avg"] = safe_div(c["own_total"], games)
        c["lobby_avg"] = safe_div(c["lobby_total"], games)
        c["diff"] = c["own_avg"] - c["lobby_avg"]
        c["diff_percent"] = percent_change(c["own_avg"], c["lobby_avg"])
    for r in hl["team_rank"].values():
        r["percent_rank_1"] = safe_div(r["am_rank_1"], games)
        r["avg_rank"] = safe_div(r["rank_sum"], games)
    return hl


# ================================================================ QUIZ / ZUSAMMENFASSUNG
def build_quiz_json(w):
    """Fertige Quizfragen (Ratespiele) aus den fertigen Stats."""
    quiz = []
    champs = w["champions"]["champions"]
    if champs:
        top3 = champs[:3]
        if len(top3) >= 2:
            quiz.append({
                "id": "most_played_champion", "type": "choice", "option_type": "champion",
                "question": "Welchen dieser Champions hast du am häufigsten gespielt?",
                "options": sorted(c["id"] for c in top3),
                "answer": top3[0]["id"],
                "reveal": [{"value": c["id"], "text": "%d Games" % c["am_games"]} for c in top3],
            })
        top = champs[0]
        quiz.append({
            "id": "games_with_top_champion", "type": "number", "option_type": "champion",
            "question": "Wie viele Games hast du mit diesem Champion gespielt?",
            "champion_id": top["id"], "answer": top["am_games"], "slider_min": 0,
            "slider_max": nice_max(top["am_games"]), "unit": "Games",
        })
        hw = find_by_id(champs, w["champions"]["highest_winrate_id"])
        if hw is not None and len(champs) >= 2:
            options = [hw] + [c for c in champs if c["id"] != hw["id"]][:3]
            quiz.append({
                "id": "highest_winrate_champion", "type": "choice", "option_type": "champion",
                "question": "Mit welchem dieser Champions hast du die höchste Winrate?",
                "options": sorted(c["id"] for c in options),
                "answer": hw["id"],
                "reveal": [{"value": c["id"], "text": "%d %% Winrate (%d Games)" % (round(c["winrate"] * 100), c["am_games"])} for c in options],
            })
        md = max(champs, key=lambda c: (c["deaths"], c["am_games"]))
        if len(champs) >= 2:
            options = [md] + [c for c in champs if c["id"] != md["id"]][:3]
            quiz.append({
                "id": "most_deaths_champion", "type": "choice", "option_type": "champion",
                "question": "Auf welchem dieser Champions bist du am häufigsten gestorben?",
                "options": sorted(c["id"] for c in options),
                "answer": md["id"],
                "reveal": [{"value": c["id"], "text": "%d Deaths" % c["deaths"]} for c in options],
            })

    played_months = sorted([m for m in w["months"]["months"] if m["am_games"] > 0], key=lambda m: (-m["am_games"], m["month"]))
    if len(played_months) >= 2:
        options = played_months[:4]
        quiz.append({
            "id": "most_active_month", "type": "choice", "option_type": "month",
            "question": "In welchem Monat hast du am meisten gespielt?",
            "options": sorted(m["month"] for m in options),
            "answer": options[0]["month"],
            "reveal": [{"value": m["month"], "text": "%d Games" % m["am_games"]} for m in options],
        })

    roles = sorted([r for r in w["roles"]["roles"] if r["am_games"] > 0], key=lambda r: (-r["am_games"], r["role"]))
    if len(roles) >= 2:
        options = roles[:4]
        quiz.append({
            "id": "main_role", "type": "choice", "option_type": "role",
            "question": "Welche Rolle hast du am häufigsten gespielt?",
            "options": sorted(r["role"] for r in options),
            "answer": options[0]["role"],
            "reveal": [{"value": r["role"], "text": "%d Games" % r["am_games"]} for r in options],
        })

    quiz.append({"id": "pentakills", "type": "number", "question": "Wie viele Pentakills hattest du?",
                 "answer": w["combat"]["pentakills"], "slider_min": 0,
                 "slider_max": nice_max(max(w["combat"]["pentakills"], 5)), "unit": "Pentakills"})
    hours = int(round(w["intro"]["time_played"] / 3600))
    quiz.append({"id": "hours_played", "type": "number", "question": "Wie viele Stunden hast du gespielt?",
                 "answer": hours, "slider_min": 0, "slider_max": nice_max(hours), "unit": "Stunden"})
    quiz.append({"id": "total_pings", "type": "number", "question": "Wie oft hast du gepingt?",
                 "answer": w["pings"]["total"], "slider_min": 0, "slider_max": nice_max(w["pings"]["total"]), "unit": "Pings"})
    quiz.append({"id": "total_kills", "type": "number", "question": "Wie viele Kills hast du gemacht?",
                 "answer": w["combat"]["kills"], "slider_min": 0, "slider_max": nice_max(w["combat"]["kills"]), "unit": "Kills"})
    return quiz


def build_summary_json(w):
    """Daten fuer die Abschlusskarte (alles Wichtige auf einen Blick)."""
    champs = w["champions"]["champions"]
    return {
        "name": w["intro"]["name"],
        "year": w["intro"]["year"],
        "am_games": w["intro"]["am_games"],
        "winrate": w["intro"]["winrate"],
        "time_played_parts": w["intro"]["time_played_parts"],
        "time_dead_parts": w["intro"]["time_dead_parts"],
        "kda": w["combat"]["kda"],
        "kills": w["combat"]["kills"],
        "deaths": w["combat"]["deaths"],
        "assists": w["combat"]["assists"],
        "pentakills": w["combat"]["pentakills"],
        "top_champion": {"id": champs[0]["id"], "am_games": champs[0]["am_games"]} if champs else None,
        "main_role": w["roles"]["main_role"],
        "total_pings": w["pings"]["total"],
        "vision_score": w["vision"]["vision_score"],
        "most_active_month": w["months"]["most_active_month"],
        "longest_win_streak": w["overall"]["longest_win_streak"]["length"],
        "longest_loss_streak": w["overall"]["longest_loss_streak"]["length"],
    }


# ================================================================ ERWEITERTE MATCHDATEN
# Zusätzliche Riot-Statistiken, die nicht in den klassischen Wrapped-Kapiteln stecken.
ADVANCED_SUM_FIELDS = [
    "physicalDamageDealt", "magicDamageDealt", "trueDamageDealt", "totalDamageDealt",
    "physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions",
    "physicalDamageTaken", "magicDamageTaken", "trueDamageTaken", "totalDamageTaken",
    "damageDealtToBuildings", "damageDealtToTurrets", "damageDealtToObjectives",
    "totalTimeSpentDead", "largestCriticalStrike", "largestKillingSpree", "longestTimeSpentLiving",
    "totalMinionsKilled", "totalAllyJungleMinionsKilled", "totalEnemyJungleMinionsKilled",
    "turretKills", "turretTakedowns", "turretsLost", "inhibitorKills", "inhibitorTakedowns",
    "inhibitorsLost", "baronKills", "dragonKills", "killingSprees", "itemsPurchased",
    "consumablesPurchased", "wardsPlaced", "wardsKilled", "detectorWardsPlaced",
    "visionWardsBoughtInGame", "sightWardsBoughtInGame", "visionScore", "timeCCingOthers",
    "totalTimeCCDealt", "totalHeal", "totalHealsOnTeammates", "spell1Casts", "spell2Casts",
    "spell3Casts", "spell4Casts"
]
ADVANCED_MAX_FIELDS = ["largestCriticalStrike", "largestKillingSpree", "largestMultiKill", "longestTimeSpentLiving"]

def create_advanced_json():
    return {"am_games": 0, "totals": {key: 0 for key in ADVANCED_SUM_FIELDS},
            "averages": {}, "records": {key: create_record() for key in ADVANCED_MAX_FIELDS},
            "match_history": []}

def update_advanced_json(match, participant, advanced):
    advanced["am_games"] += 1
    for key in ADVANCED_SUM_FIELDS:
        advanced["totals"][key] += v(participant, key)
    for key in ADVANCED_MAX_FIELDS:
        update_record(advanced["records"][key], v(participant, key), match, participant)
    # Vollständige, kompakte Matchkarte: genug für spätere Detailansichten ohne Rohdaten erneut zu parsen.
    stat_keys = set(ADVANCED_SUM_FIELDS + ["kills", "deaths", "assists", "goldEarned", "goldSpent",
        "totalDamageDealtToChampions", "totalDamageTaken", "totalMinionsKilled", "totalAllyJungleMinionsKilled",
        "totalEnemyJungleMinionsKilled", "visionScore", "wardsPlaced", "wardsKilled", "detectorWardsPlaced",
        "firstBloodKill", "firstBloodAssist", "firstTowerKill", "firstTowerAssist", "doubleKills", "tripleKills",
        "quadraKills", "pentaKills", "unrealKills", "item0", "item1", "item2", "item3", "item4", "item5", "item6",
        "basicPings"] + PING_FIELDS + SPELL_FIELDS)
    stats = {key: participant.get(key, 0) for key in stat_keys if key in participant}
    own_team = get_team_infos(match, participant["won"])
    enemy_team = get_team_infos(match, not participant["won"])
    allies, enemies = get_team_players(match, participant)
    def lobby_entry(player):
        return {"champion_id": player.get("championId"), "position": get_position(match, player),
                "won": bool(player.get("won")), "kills": v(player, "kills"), "deaths": v(player, "deaths"),
                "assists": v(player, "assists"), "damage": v(player, "totalDamageDealtToChampions"),
                "gold": v(player, "goldEarned"), "vision_score": v(player, "visionScore")}
    advanced["match_history"].append({
        "match_id": match.get("matchID"), "game_id": match.get("gameID"), "date": get_date(match),
        "start_time": match.get("startTime"), "duration": match.get("gameduration", 0),
        "game_mode": match.get("gameMode"), "game_version": match.get("gameVersion"),
        "map_id": match.get("mapID"), "champion_id": participant.get("championId"),
        "position": get_position(match, participant), "preferred_position": participant.get("preferredPosition"),
        "won": bool(participant.get("won")), "stats": stats,
        "items": [v(participant, "item%d" % i) for i in range(7)],
        "team": {"bans": (own_team or {}).get("bans", []), "objectives": (own_team or {}).get("objectives", [])},
        "enemy": {"bans": (enemy_team or {}).get("bans", []), "objectives": (enemy_team or {}).get("objectives", [])},
        "allies": [lobby_entry(player) for player in allies if player["puuid"] != participant["puuid"]],
        "enemies": [lobby_entry(player) for player in enemies]
    })

def finalize_advanced_json(advanced):
    games = advanced["am_games"]
    advanced["averages"] = {key: safe_div(value, games) for key, value in advanced["totals"].items()}
    advanced["match_history"].sort(key=lambda game: game.get("start_time") or 0)
    return advanced


# ================================================================ GESAMT-WRAPPED PRO SPIELER
def create_wrapped_json(year, name=None, puuid=None):
    return {
        "meta": {
            "year": year, "name": name, "puuid": puuid, "timezone": str(TZ),
            "info": "Quoten sind Anteile 0-1, Zeiten in Sekunden, IDs sind Riot-IDs (Data Dragon)."
        },
        "intro": create_intro_json(year, name, puuid),
        "champions": create_champions_json(),
        "months": create_months_json(year),
        "overall": create_overall_json(),
        "roles": create_roles_json(),
        "combat": create_combat_json(),
        "economy": create_economy_json(),
        "objectives": create_objectives_json(),
        "vision": create_vision_json(),
        "pings": create_pings_json(),
        "spells": create_spells_json(),
        "mates": create_mates_json(),
        "highlights": create_highlights_json(),
        "advanced": create_advanced_json()
    }
def update_wrapped_json(match, participant, wrapped):
    team_infos = get_team_infos(match, participant["won"])
    update_intro_json(match, participant, wrapped["intro"])
    update_champions_json(match, participant, team_infos, wrapped["champions"])
    update_months_json(match, participant, team_infos, wrapped["months"])
    update_overall_json(match, participant, team_infos, wrapped["overall"])
    update_roles_json(match, participant, team_infos, wrapped["roles"])
    update_combat_json(match, participant, team_infos, wrapped["combat"])
    update_economy_json(match, participant, team_infos, wrapped["economy"])
    update_objectives_json(match, participant, team_infos, wrapped["objectives"])
    update_vision_json(match, participant, team_infos, wrapped["vision"])
    update_pings_json(match, participant, team_infos, wrapped["pings"])
    update_spells_json(match, participant, team_infos, wrapped["spells"])
    update_mates_json(match, participant, team_infos, wrapped["mates"])
    update_highlights_json(match, participant, team_infos, wrapped["highlights"])
    update_advanced_json(match, participant, wrapped["advanced"])
    return wrapped
def finalize_wrapped_json(wrapped, names):
    """Berechnet alle abgeleiteten Werte und gibt ein sauberes JSON (ohne Hilfsfelder) zurueck."""
    finalize_intro_json(wrapped["intro"])
    finalize_champions_json(wrapped["intro"], wrapped["champions"])
    finalize_months_json(wrapped["months"])
    finalize_overall_json(wrapped["overall"])
    finalize_roles_json(wrapped["roles"])
    finalize_combat_json(wrapped["combat"])
    finalize_economy_json(wrapped["economy"])
    finalize_objectives_json(wrapped["objectives"])
    finalize_vision_json(wrapped["vision"])
    finalize_pings_json(wrapped["pings"])
    finalize_spells_json(wrapped["spells"])
    finalize_mates_json(wrapped["mates"], names)
    finalize_highlights_json(wrapped["highlights"])
    finalize_advanced_json(wrapped["advanced"])
    wrapped["quiz"] = build_quiz_json(wrapped)
    wrapped["summary"] = build_summary_json(wrapped)
    return clean_json(wrapped)


# ================================================================ GRUPPE
"""
Alle Matches, in denen mindestens eine Person aus der Liste vorkommt:
Stacks, Paare, Duelle, Leaderboards und Awards
"""
LEADERBOARDS = [
    # key, Award-Titel, Beschreibung, Pfad im Spieler-JSON, hoeher=besser, Einheit, Mindestgames
    ("am_games", "Der Vielspieler", "Die meisten Games", ("intro", "am_games"), True, "Games", 1),
    ("winrate", "Die Siegermaschine", "Die höchste Winrate", ("intro", "winrate"), True, "Anteil", MIN_GAMES_FOR_WINRATE),
    ("time_played", "Der Dauerzocker", "Die meiste Spielzeit", ("intro", "time_played"), True, "Sekunden", 1),
    ("time_dead", "Der Todes-Tourist", "Die meiste Zeit im Todesbildschirm", ("intro", "time_dead"), True, "Sekunden", 1),
    ("kda", "Der Überlebenskünstler", "Das beste KDA", ("combat", "kda"), True, "KDA", MIN_GAMES_FOR_WINRATE),
    ("kills", "Der Killer", "Die meisten Kills", ("combat", "kills"), True, "Kills", 1),
    ("avg_kills_low", "Der Pazifist", "Die wenigsten Kills pro Game", ("combat", "avg_kills"), False, "Kills pro Game", MIN_GAMES_FOR_WINRATE),
    ("deaths", "Der Feeder", "Die meisten Deaths", ("combat", "deaths"), True, "Deaths", 1),
    ("avg_deaths_low", "Der Unsterbliche", "Die wenigsten Deaths pro Game", ("combat", "avg_deaths"), False, "Deaths pro Game", MIN_GAMES_FOR_WINRATE),
    ("assists", "Der Teamplayer", "Die meisten Assists", ("combat", "assists"), True, "Assists", 1),
    ("pentakills", "Der Pentakill-König", "Die meisten Pentakills", ("combat", "pentakills"), True, "Pentakills", 1),
    ("avg_damage", "Der Carry", "Der höchste Schaden pro Game", ("combat", "avg_damage"), True, "Schaden pro Game", MIN_GAMES_FOR_WINRATE),
    ("avg_damage_taken", "Der Tank", "Der meiste eingesteckte Schaden pro Game", ("combat", "avg_damage_taken"), True, "Schaden pro Game", MIN_GAMES_FOR_WINRATE),
    ("heals_on_teammates", "Der Heiler", "Die meiste Heilung auf Teammates", ("combat", "heals_on_teammates"), True, "Heilung", 1),
    ("time_ccing_others", "Der Crowd-Controller", "Die meiste CC-Zeit", ("combat", "time_ccing_others"), True, "Sekunden", 1),
    ("first_blood_kills", "Der Erstblut-Jäger", "Die meisten First Bloods", ("combat", "first_blood_kills"), True, "First Bloods", 1),
    ("gold_per_min", "Der Gold-Magnet", "Das meiste Gold pro Minute", ("economy", "gold_per_min"), True, "Gold pro Min.", MIN_GAMES_FOR_WINRATE),
    ("cs_per_min", "Der Farmer", "Das meiste CS pro Minute", ("economy", "cs_per_min"), True, "CS pro Min.", MIN_GAMES_FOR_WINRATE),
    ("vision_per_min", "Der Aufklärer", "Der höchste Vision Score pro Minute", ("vision", "vision_per_min"), True, "Vision pro Min.", MIN_GAMES_FOR_WINRATE),
    ("control_wards", "Der Ward-Händler", "Die meisten Control Wards", ("vision", "detector_wards_placed"), True, "Control Wards", 1),
    ("pings_per_game", "Der Ping-König", "Die meisten Pings pro Game", ("pings", "per_game"), True, "Pings pro Game", MIN_GAMES_FOR_WINRATE),
    ("pings_total", "Der Dauer-Pinger", "Die meisten Pings insgesamt", ("pings", "total"), True, "Pings", 1),
    ("turret_takedowns", "Der Turmzerstörer", "Die meisten Turm-Takedowns", ("objectives", "personal", "turret_takedowns"), True, "Türme", 1),
    ("dragon_kills", "Der Drachenjäger", "Die meisten Drachen", ("objectives", "personal", "dragon_kills"), True, "Drachen", 1),
    ("baron_kills", "Der Baron-Dieb", "Die meisten Barone", ("objectives", "personal", "baron_kills"), True, "Barone", 1),
    ("win_streak", "Die Siegesserie", "Die längste Siegesserie", ("overall", "longest_win_streak", "length"), True, "Games", 1),
    ("loss_streak", "Der Tilter", "Die längste Niederlagenserie", ("overall", "longest_loss_streak", "length"), True, "Games", 1),
    ("night_games", "Der Nachtschwärmer", "Die meisten Games zwischen 0 und 6 Uhr", ("overall", "am_night_games"), True, "Games", 1),
    ("morning_games", "Der Frühaufsteher", "Die meisten Games zwischen 6 und 10 Uhr", ("overall", "am_morning_games"), True, "Games", 1),
    ("active_days", "Der Stammgast", "Die meisten verschiedenen Spieltage", ("overall", "active_days"), True, "Tage", 1),
]


def create_group_json(players):
    return {
        "players": [{"puuid": p, "name": n} for p, n in players.items()],
        "am_games": 0,
        "time_played": 0,
        "time_played_parts": None,
        "am_games_opposing": 0,
        "games_by_player_count": [],
        "months": [{"month": m, "name": MONTH_NAMES[m - 1], "am_games": 0, "time_played": 0} for m in range(1, 13)],
        "games_per_day": [],
        "stack_sizes": [],
        "stacks": [],
        "pairs": [],
        "duels": [],
        "best_stack": None,
        "worst_stack": None,
        "most_played_stack": None,
        "player_summaries": [],
        "leaderboards": [],
        "awards": [],
        "_names": dict(players),
        "_counts": {},
        "_days": {},
        "_stacks": {},
        "_pairs": {},
        "_duels": {}
    }
def _count_group(store, ids, won):
    entry = store.setdefault("|".join(ids), {"puuids": list(ids), "am_games": 0, "am_wins": 0})
    entry["am_games"] += 1
    if won:
        entry["am_wins"] += 1
def _update_duel(duels, winner, loser):
    a_id, b_id = sorted([winner["puuid"], loser["puuid"]])
    p_a = winner if winner["puuid"] == a_id else loser
    p_b = loser if winner["puuid"] == a_id else winner
    e = duels.setdefault(a_id + "|" + b_id, {
        "a": a_id, "b": b_id, "am_games": 0, "a_wins": 0, "b_wins": 0, "a_winrate": 0,
        "am_lane_duels": 0, "a_lane_wins": 0, "b_lane_wins": 0,
        "a_kills": 0, "a_deaths": 0, "a_assists": 0, "a_damage": 0,
        "b_kills": 0, "b_deaths": 0, "b_assists": 0, "b_damage": 0
    })
    e["am_games"] += 1
    if p_a["won"]:
        e["a_wins"] += 1
    else:
        e["b_wins"] += 1
    return e, p_a, p_b
def update_group_json(match, present, group_json):
    """present = alle Spieler aus der Liste, die in diesem Match vorkommen."""
    group_json["am_games"] += 1
    group_json["time_played"] += match["gameduration"]
    n = len(present)
    group_json["_counts"][n] = group_json["_counts"].get(n, 0) + 1

    start = get_local_start(match)
    month = group_json["months"][start.month - 1]
    month["am_games"] += 1
    month["time_played"] += match["gameduration"]
    day = group_json["_days"].setdefault(start.strftime("%Y-%m-%d"), {"am_games": 0, "time_played": 0})
    day["am_games"] += 1
    day["time_played"] += match["gameduration"]

    winners = [p for p in present if p["won"]]
    losers = [p for p in present if not p["won"]]
    for members, won in ((winners, True), (losers, False)):
        if len(members) >= 2:
            ids = sorted(p["puuid"] for p in members)
            _count_group(group_json["_stacks"], ids, won)
            for pair in combinations(ids, 2):
                _count_group(group_json["_pairs"], list(pair), won)
    if winners and losers:
        group_json["am_games_opposing"] += 1
        for w in winners:
            for l in losers:
                e, p_a, p_b = _update_duel(group_json["_duels"], w, l)
                pos_a = get_position(match, p_a)
                pos_b = get_position(match, p_b)
                if pos_a in ROLES and pos_a == pos_b:
                    e["am_lane_duels"] += 1
                    if p_a["won"]:
                        e["a_lane_wins"] += 1
                    else:
                        e["b_lane_wins"] += 1
                    for side, p in (("a", p_a), ("b", p_b)):
                        e[side + "_kills"] += v(p, "kills")
                        e[side + "_deaths"] += v(p, "deaths")
                        e[side + "_assists"] += v(p, "assists")
                        e[side + "_damage"] += v(p, "totalDamageDealtToChampions")
    return group_json
def finalize_group_json(group_json):
    names = group_json["_names"]
    group_json["time_played_parts"] = split_duration(group_json["time_played"])
    group_json["games_by_player_count"] = [{"am_players": k, "am_games": c} for k, c in sorted(group_json["_counts"].items())]
    group_json["games_per_day"] = [{"date": dt, "am_games": d["am_games"], "time_played": d["time_played"]}
                                   for dt, d in sorted(group_json["_days"].items())]

    def build(store):
        result = []
        for e in store.values():
            result.append({"puuids": e["puuids"], "names": [names.get(p) for p in e["puuids"]], "size": len(e["puuids"]),
                           "am_games": e["am_games"], "am_wins": e["am_wins"],
                           "winrate": safe_div(e["am_wins"], e["am_games"])})
        result.sort(key=lambda e: (-e["am_games"], e["puuids"]))
        return result
    group_json["stacks"] = build(group_json["_stacks"])
    group_json["pairs"] = build(group_json["_pairs"])

    sizes = {}
    for s in group_json["stacks"]:
        entry = sizes.setdefault(s["size"], {"size": s["size"], "am_games": 0, "am_wins": 0, "winrate": 0})
        entry["am_games"] += s["am_games"]
        entry["am_wins"] += s["am_wins"]
    for entry in sizes.values():
        entry["winrate"] = safe_div(entry["am_wins"], entry["am_games"])
    group_json["stack_sizes"] = [sizes[k] for k in sorted(sizes)]

    stacks = group_json["stacks"]
    if stacks:
        group_json["most_played_stack"] = stacks[0]
    group_json["best_stack"] = pick_extreme(stacks, key=lambda s: (s["winrate"], s["am_games"]))
    group_json["worst_stack"] = pick_extreme(stacks, key=lambda s: (s["winrate"], -s["am_games"]), highest=False)

    duels = []
    for e in group_json["_duels"].values():
        e["a_name"] = names.get(e["a"])
        e["b_name"] = names.get(e["b"])
        e["a_winrate"] = safe_div(e["a_wins"], e["am_games"])
        duels.append(e)
    duels.sort(key=lambda e: (-e["am_games"], e["a"], e["b"]))
    group_json["duels"] = duels
    return group_json
def build_group_leaderboards(group_json, results):
    """results: puuid -> fertiges (bereinigtes) Spieler-JSON. Erzeugt Leaderboards, Awards und Spieler-Uebersicht."""
    names = group_json["_names"]
    group_json["player_summaries"] = []
    for puuid, w in results.items():
        champs = w["champions"]["champions"]
        group_json["player_summaries"].append({
            "puuid": puuid, "name": names.get(puuid),
            "am_games": w["intro"]["am_games"], "winrate": w["intro"]["winrate"],
            "kda": w["combat"]["kda"], "time_played": w["intro"]["time_played"],
            "top_champion_id": champs[0]["id"] if champs else None,
            "main_role": w["roles"]["main_role"],
        })
    group_json["player_summaries"].sort(key=lambda p: -p["am_games"])

    leaderboards = []
    for key, award, description, path, higher, unit, min_games in LEADERBOARDS:
        entries = []
        for puuid, w in results.items():
            if w["intro"]["am_games"] < min_games:
                continue
            value = get_path(w, path)
            if value is None:
                continue
            entries.append({"puuid": puuid, "name": names.get(puuid), "value": value})
        entries.sort(key=lambda e: -e["value"] if higher else e["value"])
        for rank, e in enumerate(entries, start=1):
            e["rank"] = rank
        leaderboards.append({"key": key, "award": award, "description": description, "unit": unit,
                             "higher_is_better": higher, "min_games": min_games, "entries": entries})
    group_json["leaderboards"] = leaderboards
    group_json["awards"] = [{"key": lb["key"], "award": lb["award"], "description": lb["description"], "unit": lb["unit"],
                             "podium": lb["entries"][:3]} for lb in leaderboards if lb["entries"]]
    return group_json
