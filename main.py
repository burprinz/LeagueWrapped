"""Erzeugt League-Wrapped-JSONs aus privaten Match- und Account-Dateien.

Die Account-Dateien werden automatisch aus dem konfigurierten accounts-Ordner
und die Match-Dateien aus dem matches-Ordner gelesen. Rohdaten bleiben dort.
"""
from __future__ import annotations
import argparse
import json
import re
from datetime import datetime
from pathlib import Path
import jsonreader as jr

ROOT = Path(__file__).resolve().parent
DEFAULT_ACCOUNTS = Path(r"F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\accounts")
DEFAULT_MATCHES = Path(r"F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\matches")
DEFAULT_OUTPUT = ROOT / "data" / "wrapped"
DEFAULT_CONFIG = ROOT / "config.json"

def compact_dump(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

def load_players(accounts_dir: Path) -> dict[str, str]:
    if not accounts_dir.is_dir():
        raise SystemExit(f"Account-Ordner nicht gefunden: {accounts_dir}")
    players: dict[str, str] = {}
    account_files = sorted(accounts_dir.rglob("*.json"))
    for path in account_files:
        try:
            account = json.loads(path.read_text(encoding="utf-8-sig"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            print(f"Account übersprungen: {path.name} ({exc})")
            continue
        puuid = str(account.get("puuid") or "").strip()
        game_name = str(account.get("gameName") or "").strip()
        tag_line = str(account.get("tagLine") or "").strip()
        if not puuid or not game_name:
            print(f"Account übersprungen: {path.name} (puuid oder gameName fehlt)")
            continue
        display_name = f"{game_name}#{tag_line}" if tag_line else game_name
        if puuid in players:
            print(f"Doppelter Account ignoriert: {path.name} ({display_name})")
            continue
        players[puuid] = display_name
    if not players:
        raise SystemExit(f"Keine gültigen Account-JSONs in {accounts_dir} gefunden. Erwartet werden puuid, gameName und tagLine.")
    return players

def main() -> None:
    parser = argparse.ArgumentParser(description="League Wrapped aus Account- und Match-JSONs erzeugen")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="Ordner mit Riot-Account-JSONs (Standard: dein leagueData/accounts-Ordner)")
    parser.add_argument("--matches", default=str(DEFAULT_MATCHES), help="Ordner mit privaten League-Match-JSONs")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="JSON-Konfiguration mit Jahr und Zeitzone")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Ausgabeordner für die fertigen Wrapped-JSONs")
    args = parser.parse_args()

    config_path = Path(args.config).expanduser().resolve()
    if not config_path.is_file():
        raise SystemExit(f"Konfiguration nicht gefunden: {config_path}")
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    year = int(config.get("year", datetime.now().year))
    try:
        from zoneinfo import ZoneInfo
        jr.TZ = ZoneInfo(config.get("timezone", "Europe/Berlin"))
    except Exception:
        print("Hinweis: Zeitzone nicht verfügbar; verwende UTC.")

    accounts_dir = Path(args.accounts).expanduser().resolve()
    match_dir = Path(args.matches).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    players = load_players(accounts_dir)
    if not match_dir.is_dir():
        raise SystemExit(f"Match-Ordner nicht gefunden: {match_dir}")
    match_files = sorted(match_dir.rglob("*.json"))
    if not match_files:
        raise SystemExit(f"Keine Match-JSON-Dateien gefunden in: {match_dir}")

    allowed_modes = config.get("allowed_game_modes")
    player_data = {puuid: jr.create_wrapped_json(year, name, puuid) for puuid, name in players.items()}
    group_data = jr.create_group_json(players)
    seen_matches: set[str] = set()
    files_read = matches_used = remakes = invalid = duplicates = 0

    for path in match_files:
        files_read += 1
        try:
            match = jr.read_json(path)
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
            print(f"Match übersprungen: {path.name} ({exc})")
            continue
        match_id = str(match.get("matchID") or match.get("gameID") or path.name)
        if match_id in seen_matches:
            duplicates += 1
            continue
        if not jr.is_in_year(match, year):
            continue
        if allowed_modes and match.get("gameMode") not in allowed_modes:
            continue
        present = [p for p in match.get("matchParticipants", []) if p.get("puuid") in players]
        if not present:
            continue
        seen_matches.add(match_id)
        if jr.is_remake(match):
            remakes += 1
            for participant in present:
                player_data[participant["puuid"]]["intro"]["am_remakes"] += 1
            continue
        if not jr.is_valid_match(match):
            invalid += 1
            continue
        matches_used += 1
        for participant in present:
            jr.update_wrapped_json(match, participant, player_data[participant["puuid"]])
        jr.update_group_json(match, present, group_data)

    manifest_players = []
    results = {}
    used_filenames: set[str] = set()
    for puuid, wrapped in player_data.items():
        result = jr.finalize_wrapped_json(wrapped, players)
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", players[puuid]).strip("_") or "player"
        filename = f"wrapped_{safe_name}.json"
        if filename in used_filenames:
            filename = f"wrapped_{safe_name}_{puuid[:8]}.json"
        used_filenames.add(filename)
        compact_dump(output_dir / "players" / filename, result)
        results[puuid] = result
        manifest_players.append({"name": players[puuid], "file": f"players/{filename}", "games": result["intro"]["am_games"]})

    if len(players) > 1:
        group_data = jr.finalize_group_json(group_data)
        group_data = jr.build_group_leaderboards(group_data, results)
        compact_dump(output_dir / "wrapped_group.json", jr.clean_json(group_data))

    manifest = {
        "year": year,
        "generated_at": datetime.now().astimezone().isoformat(),
        "players": manifest_players,
        "group": "wrapped_group.json" if len(players) > 1 else None,
        "source_matches": files_read,
        "matches_used": matches_used,
    }
    compact_dump(output_dir / "manifest.json", manifest)
    print(f"Accounts gefunden: {len(players)}")
    for name in players.values():
        print(f"  - {name}")
    print(f"Matches gelesen: {files_read} · verwendet: {matches_used}")
    print(f"Remakes: {remakes} · ungültige Matches: {invalid} · Duplikate: {duplicates}")
    print(f"Wrapped-Ausgabe: {output_dir}")

if __name__ == "__main__":
    main()
