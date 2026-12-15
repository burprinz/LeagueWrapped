"""Erzeugt League-Wrapped-JSONs aus privaten Match- und Account-Dateien.

Die Account-Dateien werden automatisch aus dem konfigurierten accounts-Ordner
und die Match-Dateien aus dem matches-Ordner gelesen. Rohdaten bleiben dort.
"""
from __future__ import annotations
import argparse
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
import jsonreader as jr

ROOT = Path(__file__).resolve().parent
DEFAULT_ACCOUNTS = Path(r"F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\accounts")
DEFAULT_MATCHES = Path(r"F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\matches")
DEFAULT_OUTPUT = ROOT / "data" / "wrapped"
DEFAULT_CONFIG = ROOT / "config.json"
DEFAULT_ACCOUNT_GROUPS = ROOT / "data" / "zweitaccounts.txt"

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

def normalize_account_name(value: str) -> str:
    """Normalize Riot IDs for matching despite spacing/case differences."""
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(value.split())

def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", value).strip("-_").lower()
    return slug or "player"

def load_user_groups(path: Path, players: dict[str, str]) -> dict[str, list[str]]:
    if not path.is_file():
        raise SystemExit(f"Zweitaccount-Datei nicht gefunden: {path}")
    lookup: dict[str, list[str]] = {}
    for puuid, name in players.items():
        lookup.setdefault(normalize_account_name(name), []).append(puuid)
    groups: dict[str, list[str]] = {}
    assigned: set[str] = set()
    for line_no, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            print(f"Zweitaccount-Zeile {line_no} ignoriert (Doppelpunkt fehlt): {line}")
            continue
        user, raw_accounts = line.split(":", 1)
        user = user.strip()
        if not user:
            print(f"Zweitaccount-Zeile {line_no} ignoriert (Spielername fehlt)")
            continue
        puuids: list[str] = []
        for account_name in raw_accounts.split(","):
            key = normalize_account_name(account_name)
            matches = lookup.get(key, []) if key else []
            if not matches:
                print(f"Nicht zugeordneter Account in Zeile {line_no}: {account_name.strip()}")
                continue
            for puuid in matches:
                if puuid in assigned:
                    print(f"Account mehrfach zugeordnet; erste Zuordnung bleibt: {players[puuid]}")
                    continue
                assigned.add(puuid)
                puuids.append(puuid)
        if puuids:
            groups[user] = puuids
    # Accounts ohne explizite Gruppe bleiben als einzelne User sichtbar.
    for puuid, name in players.items():
        if puuid not in assigned:
            groups[name] = [puuid]
    return groups

def unique_slug(name: str, used: set[str]) -> str:
    base = slugify(name)
    slug = base
    suffix = 2
    while slug in used:
        slug = f"{base}-{suffix}"
        suffix += 1
    used.add(slug)
    return slug

def main() -> None:
    parser = argparse.ArgumentParser(description="League Wrapped aus Account- und Match-JSONs erzeugen")
    parser.add_argument("--accounts", default=str(DEFAULT_ACCOUNTS), help="Ordner mit Riot-Account-JSONs (Standard: dein leagueData/accounts-Ordner)")
    parser.add_argument("--matches", default=str(DEFAULT_MATCHES), help="Ordner mit privaten League-Match-JSONs")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="JSON-Konfiguration mit Jahr und Zeitzone")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Ausgabeordner für die fertigen Wrapped-JSONs")
    parser.add_argument("--account-groups", default=str(DEFAULT_ACCOUNT_GROUPS), help="Zuordnung der Zweitaccounts im Format User:Account#Tag,...")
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
    user_groups = load_user_groups(Path(args.account_groups).expanduser().resolve(), players)
    if not match_dir.is_dir():
        raise SystemExit(f"Match-Ordner nicht gefunden: {match_dir}")
    match_files = sorted(match_dir.rglob("*.json"))
    if not match_files:
        raise SystemExit(f"Keine Match-JSON-Dateien gefunden in: {match_dir}")

    allowed_modes = config.get("allowed_game_modes")
    player_data = {puuid: jr.create_wrapped_json(year, name, puuid) for puuid, name in players.items()}
    user_data = {
        user: jr.create_wrapped_json(year, user, puuids[0] if puuids else None)
        for user, puuids in user_groups.items()
    }
    for user, puuids in user_groups.items():
        user_data[user]["meta"]["accounts"] = [players[puuid] for puuid in puuids]
        user_data[user]["meta"]["account_puuids"] = puuids
    puuid_to_user = {puuid: user for user, puuids in user_groups.items() for puuid in puuids}
    account_priority = {puuid: index for puuids in user_groups.values() for index, puuid in enumerate(puuids)}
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
        # By User erhält pro Match höchstens einen Teilnehmer je Spieler.
        user_participants: dict[str, dict] = {}
        for participant in present:
            user = puuid_to_user[participant["puuid"]]
            current_participant = user_participants.get(user)
            if current_participant is None or account_priority[participant["puuid"]] < account_priority[current_participant["puuid"]]:
                user_participants[user] = participant
        if jr.is_remake(match):
            remakes += 1
            for participant in present:
                player_data[participant["puuid"]]["intro"]["am_remakes"] += 1
            for user, participant in user_participants.items():
                user_data[user]["intro"]["am_remakes"] += 1
            continue
        if not jr.is_valid_match(match):
            invalid += 1
            continue
        matches_used += 1
        for participant in present:
            jr.update_wrapped_json(match, participant, player_data[participant["puuid"]])
        for user, participant in user_participants.items():
            jr.update_wrapped_json(match, participant, user_data[user])
        jr.update_group_json(match, present, group_data)

    manifest_players = []
    manifest_users = []
    results = {}
    used_filenames: set[str] = set()
    account_slugs: set[str] = set()
    account_entries: dict[str, dict] = {}
    for puuid, wrapped in player_data.items():
        result = jr.finalize_wrapped_json(wrapped, players)
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", players[puuid]).strip("_") or "player"
        filename = f"wrapped_{safe_name}.json"
        if filename in used_filenames:
            filename = f"wrapped_{safe_name}_{puuid[:8]}.json"
        used_filenames.add(filename)
        compact_dump(output_dir / "players" / filename, result)
        results[puuid] = result
        slug = unique_slug(players[puuid], account_slugs)
        account_entry = {"id": slug, "name": players[puuid], "file": f"players/{filename}",
                         "games": result["intro"]["am_games"]}
        account_entries[puuid] = account_entry
        manifest_players.append(account_entry)

    user_slugs: set[str] = set()
    user_filenames: set[str] = set()
    for user, puuids in user_groups.items():
        result = jr.finalize_wrapped_json(user_data[user], players)
        safe_name = slugify(user)
        filename = f"wrapped_{safe_name}.json"
        if filename in user_filenames:
            filename = f"wrapped_{safe_name}_{len(manifest_users) + 1}.json"
        user_filenames.add(filename)
        compact_dump(output_dir / "users" / filename, result)
        slug = unique_slug(user, user_slugs)
        manifest_users.append({"id": slug, "name": user, "file": f"users/{filename}",
                               "accounts": [account_entries[p] for p in puuids],
                               "games": result["intro"]["am_games"]})

    if len(players) > 1:
        group_data = jr.finalize_group_json(group_data)
        group_data = jr.build_group_leaderboards(group_data, results)
        compact_dump(output_dir / "wrapped_group.json", jr.clean_json(group_data))

    manifest = {
        "year": year,
        "generated_at": datetime.now().astimezone().isoformat(),
        "players": manifest_players,
        "users": manifest_users,
        "group": "wrapped_group.json" if len(players) > 1 else None,
        "source_matches": files_read,
        "matches_used": matches_used,
    }
    compact_dump(output_dir / "manifest.json", manifest)
    print(f"Accounts gefunden: {len(players)}")
    print(f"By-User-Datensätze: {len(user_groups)}")
    for name in players.values():
        print(f"  - {name}")
    print(f"Matches gelesen: {files_read} · verwendet: {matches_used}")
    print(f"Remakes: {remakes} · ungültige Matches: {invalid} · Duplikate: {duplicates}")
    print(f"Wrapped-Ausgabe: {output_dir}")

if __name__ == "__main__":
    main()
