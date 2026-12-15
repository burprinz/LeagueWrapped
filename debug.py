"""Debug the lane assignment for a player in each match."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import jsonreader as jr
from main import DEFAULT_ACCOUNTS, DEFAULT_MATCHES, load_players


def resolve_player(player_query: str, players: dict[str, str]) -> tuple[str, str]:
    """Find a player by PUUID, Name#Tag, or gameName."""
    query = player_query.strip()
    if query in players:
        return query, players[query]

    query_lower = query.lower()
    # Exact match on Name#Tag.
    for puuid, display_name in players.items():
        if display_name.lower() == query_lower:
            return puuid, display_name

    # Match by gameName without #Tag if the result is unique.
    matches = [
        (puuid, display_name)
        for puuid, display_name in players.items()
        if display_name.split("#", 1)[0].lower() == query_lower
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        names = ", ".join(m[1] for m in matches)
        raise ValueError(f"Multiple players match '{player_query}': {names}")

    raise ValueError(f"Player '{player_query}' was not found in the account files.")


def determine_position(match: dict, participant: dict) -> str | None:
    """Determine the lane, using jr.get_position when available and local logic otherwise."""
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
    """Print the lane assignment inputs and result for each of the player's matches."""
    players = load_players(Path(accounts_dir))
    puuid, display_name = resolve_player(player, players)

    match_path = Path(matches_dir)
    if not match_path.is_dir():
        raise FileNotFoundError(f"Match folder not found: {match_path}")

    match_files = sorted(match_path.rglob("*.json"))
    seen_matches: set[str] = set()
    results: list[dict] = []

    print(f"Lane assignment for: {display_name} ({puuid})")
    print(f"jsonreader path: {getattr(jr, '__file__', 'unknown')}")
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

        # Collect relevant values from the participant record.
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

        # Explain the lane assignment.
        if actual_position != "BOTTOM":
            reason = f"actualPosition is '{actual_position}' (!= 'BOTTOM'); use it as-is."
        elif len(bottom_players) != 2:
            reason = f"actualPosition is 'BOTTOM', but the team has {len(bottom_players)} BOTTOM players (!= 2); keep 'BOTTOM'."
        else:
            support_candidate = min(bottom_players, key=lambda b: b["totalMinionsKilled"])
            if support_candidate["puuid"] == puuid:
                reason = (
                    f"Two BOTTOM players are on the team. The player has less lane CS ({own_minions}) "
                    f"than the teammate, so the position is corrected to 'UTILITY'."
                )
            else:
                reason = (
                    f"Two BOTTOM players are on the team. The player has at least as much lane CS ({own_minions}) "
                    f"as the support candidate ({support_candidate['totalMinionsKilled']}), so the position remains 'BOTTOM'."
                )

        # Include any other position and role fields from the participant JSON.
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

        # Print a readable summary.
        role_labels = getattr(jr, "ROLE_LABELS", {})
        print(f"Match: {match_id} | Date: {entry['date']} | Mode: {entry['game_mode']} | Champion: {entry['champion_id']}")
        print(f"  -> actualPosition      : {actual_position}")
        print(f"  -> preferredPosition   : {preferred_position}")
        for k, val in extra_pos_fields.items():
            print(f"  -> {k:<19} : {val}")
        print(f"  -> totalMinionsKilled  : {own_minions} (jungle CS: {jungle_minions})")
        print(f"  -> BOTTOM players      : {len(bottom_players)}")
        for bp in bottom_players:
            marker = " <-- TARGET PLAYER" if bp["is_target_player"] else ""
            print(f"       * {bp['name']} (Champ {bp['championId']}): totalMinionsKilled = {bp['totalMinionsKilled']}{marker}")
        print(f"  => Assigned lane       : {determined_lane} ({role_labels.get(determined_lane, determined_lane)})")
        print(f"  => Reason              : {reason}")
        print("-" * 90)

    print(f"Done. Checked {len(results)} matches.")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Debug lane assignment for a player in each match")
    parser.add_argument("player", help="Player name (for example, 'Name#EUW') or PUUID")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="Path to the accounts folder")
    parser.add_argument("--matches", default=str(DEFAULT_MATCHES), help="Path to the matches folder")
    args = parser.parse_args()

    debug_player_lanes(args.player, accounts_dir=args.accounts, matches_dir=args.matches)
