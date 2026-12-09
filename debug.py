"""Debug-Skript zur Überprüfung der Lanebestimmung pro Match für einen Spieler."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import jsonreader as jr
from main import DEFAULT_ACCOUNTS, DEFAULT_MATCHES, load_players


def resolve_player(player_query: str, players: dict[str, str]) -> tuple[str, str]:
    """Sucht einen Spieler anhand von PUUID oder Name#Tag (bzw. gameName)."""
    query = player_query.strip()
    if query in players:
        return query, players[query]

    query_lower = query.lower()
    # Exakter Match auf Name#Tag
    for puuid, display_name in players.items():
        if display_name.lower() == query_lower:
            return puuid, display_name

    # Match nur auf gameName (ohne #Tag), falls eindeutig
    matches = [
        (puuid, display_name)
        for puuid, display_name in players.items()
        if display_name.split("#", 1)[0].lower() == query_lower
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(m[1] for m in matches)
        raise ValueError(f"Mehrere Spieler gefunden für '{player_query}': {names}")

    raise ValueError(f"Spieler '{player_query}' nicht in den Account-Dateien gefunden.")


def determine_position(match: dict, participant: dict) -> str | None:
    """Bestimmt die Lane (nutzt jr.get_position, falls vorhanden, sonst Fallback auf die interne Logik)."""
    if hasattr(jr, "get_position"):
        return jr.get_position(match, participant)

    pos = participant.get("actualPosition")
    if pos != "BOTTOM":
        return pos

    team, _ = jr.get_team_players(match, participant)
    bottoms = [p for p in team if p.get("actualPosition") == "BOTTOM"]
    if len(bottoms) == 2:
        support = min(bottoms, key=lambda p: jr.v(p, "totalMinionsKilled"))
        if support.get("puuid") == participant.get("puuid"):
            return "UTILITY"
    return pos


def debug_player_lanes(
    player: str,
    accounts_dir: str | Path = DEFAULT_ACCOUNTS,
    matches_dir: str | Path = DEFAULT_MATCHES,
) -> list[dict]:
    """Gibt für jedes Match des Spielers die Variablen und das Ergebnis der Lanebestimmung aus."""
    players = load_players(Path(accounts_dir))
    puuid, display_name = resolve_player(player, players)

    match_path = Path(matches_dir)
    if not match_path.is_dir():
        raise FileNotFoundError(f"Match-Ordner nicht gefunden: {match_path}")

    match_files = sorted(match_path.rglob("*.json"))
    seen_matches: set[str] = set()
    results: list[dict] = []

    print(f"Lanebestimmung für: {display_name} ({puuid})")
    print(f"jsonreader Pfad: {getattr(jr, '__file__', 'unbekannt')}")
    print("=" * 90)

    for path in match_files:
        try:
            match = jr.read_json(path)
        except (json.JSONDecodeError, OSError, UnicodeDecodeError):
            continue

        match_id = str(match.get("matchID") or match.get("gameID") or path.name)
        if match_id in seen_matches:
            continue

        participant = jr.find_player_in_match(match, puuid)
        if participant is None:
            continue
        seen_matches.add(match_id)

        # Alle relevanten Variablen aus dem Match-Teilnehmerobjekt sammeln
        actual_position = participant.get("actualPosition")
        preferred_position = participant.get("preferredPosition")
        individual_position = participant.get("individualPosition")
        team_position = participant.get("teamPosition")
        lane = participant.get("lane")
        role = participant.get("role")
        won = participant.get("won")
        own_minions = jr.v(participant, "totalMinionsKilled")
        jungle_minions = jr.v(participant, "totalAllyJungleMinionsKilled") + jr.v(
            participant, "totalEnemyJungleMinionsKilled"
        )

        team, _ = jr.get_team_players(match, participant)
        bottom_players = [
            {
                "puuid": p.get("puuid"),
                "name": players.get(p.get("puuid"), p.get("summonerName") or p.get("puuid", "?")[:8]),
                "championId": p.get("championId"),
                "actualPosition": p.get("actualPosition"),
                "totalMinionsKilled": jr.v(p, "totalMinionsKilled"),
                "is_target_player": p.get("puuid") == puuid,
            }
            for p in team
            if p.get("actualPosition") == "BOTTOM"
        ]

        determined_lane = determine_position(match, participant)

        # Begründung ableiten
        if actual_position != "BOTTOM":
            reason = f"actualPosition ist '{actual_position}' (!= 'BOTTOM'), wird direkt übernommen."
        elif len(bottom_players) != 2:
            reason = f"actualPosition ist 'BOTTOM', aber es gibt {len(bottom_players)} BOTTOM-Spieler im Team (!= 2) -> bleibt 'BOTTOM'."
        else:
            support_candidate = min(bottom_players, key=lambda b: b["totalMinionsKilled"])
            if support_candidate["puuid"] == puuid:
                reason = (
                    f"2 BOTTOM-Spieler im Team: Spieler hat weniger Lane-CS ({own_minions}) "
                    f"als Teammate -> korrigiert zu 'UTILITY'."
                )
            else:
                reason = (
                    f"2 BOTTOM-Spieler im Team: Spieler hat mehr/gleich viel Lane-CS ({own_minions}) "
                    f"wie Support-Kandidat ({support_candidate['totalMinionsKilled']}) -> bleibt 'BOTTOM'."
                )

        # Alle weiteren Positions-/Rollenfelder im Participant-JSON zur Sicherheit erfassen
        extra_pos_fields = {
            k: participant[k]
            for k in ("individualPosition", "teamPosition", "lane", "role", "position")
            if k in participant
        }

        entry = {
            "match_id": match_id,
            "date": jr.get_date(match) if "startTime" in match else None,
            "game_mode": match.get("gameMode"),
            "champion_id": participant.get("championId"),
            "won": won,
            "variables": {
                "actualPosition": actual_position,
                "preferredPosition": preferred_position,
                **extra_pos_fields,
                "totalMinionsKilled": own_minions,
                "jungleMinionsKilled": jungle_minions,
                "team_bottom_count": len(bottom_players),
                "team_bottom_players": bottom_players,
            },
            "determined_lane": determined_lane,
            "reason": reason,
        }
        results.append(entry)

        # Übersichtliche Konsolenausgabe
        role_labels = getattr(jr, "ROLE_LABELS", {})
        print(f"Match: {match_id} | Datum: {entry['date']} | Mode: {entry['game_mode']} | Champ: {entry['champion_id']}")
        print(f"  -> actualPosition      : {actual_position}")
        print(f"  -> preferredPosition   : {preferred_position}")
        for k, val in extra_pos_fields.items():
            print(f"  -> {k:<19} : {val}")
        print(f"  -> totalMinionsKilled  : {own_minions} (Jungle CS: {jungle_minions})")
        print(f"  -> BOTTOM-Spieler Team : {len(bottom_players)}")
        for bp in bottom_players:
            marker = " <-- SPIELER" if bp["is_target_player"] else ""
            print(f"       * {bp['name']} (Champ {bp['championId']}): totalMinionsKilled = {bp['totalMinionsKilled']}{marker}")
        print(f"  => Bestimmte Lane      : {determined_lane} ({role_labels.get(determined_lane, determined_lane)})")
        print(f"  => Begründung          : {reason}")
        print("-" * 90)

    print(f"Fertig. Insgesamt {len(results)} Matches geprüft.")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Lanebestimmung pro Match für einen Spieler debuggen")
    parser.add_argument("player", help="Spielername (z.B. 'Name#EUW') oder PUUID")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="Pfad zum accounts-Ordner")
    parser.add_argument("--matches", default=str(DEFAULT_MATCHES), help="Pfad zum matches-Ordner")
    args = parser.parse_args()

    debug_player_lanes(args.player, accounts_dir=args.accounts, matches_dir=args.matches)