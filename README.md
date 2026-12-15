# League Wrapped

## Wrapped-Daten lokal erzeugen

`main.py` liest die Riot-Accountdateien und Match-JSONs aus den konfigurierten Ordnern. Standardmäßig sind das:

- Accounts: `F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\accounts`
- Matches: `F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\matches`
- Accountgruppen: `data/zweitaccounts.txt`

Accountgruppen stehen je Zeile im Format `Spielername:Account#Tag,Account#Tag`. Der Accountabgleich ignoriert Groß-/Kleinschreibung und Leerzeichen. Accounts, die keiner Gruppe zugeordnet sind, erscheinen als eigener By-User-Eintrag. Nicht gefundene Konten werden beim Lauf gemeldet.

```bash
python main.py
```

Optional lassen sich Quellen und Ausgabeordner mit `--accounts`, `--matches`, `--account-groups`, `--config` und `--output` überschreiben. Match-Rohdaten werden nicht in dieses Projekt kopiert.

## Ausgabestruktur und GitHub Pages

Das Skript erzeugt die JSONs unter `data/wrapped/`. `index.html` liest das Manifest und zeigt auf der Startseite die User. Ein Profil wird über Query-Routing geöffnet; die URL enthält Typ und ID:

```text
index.html (Startseite und Query-Routen für Profile)
data/wrapped/manifest.json
data/wrapped/players/*.json
data/wrapped/users/*.json
```

GitHub Pages liefert diese Dateien ohne Server aus. Query-URLs laden weiterhin dieselbe `index.html`; Reloads und Bookmarks funktionieren ohne 404-Fallback. Relative Datenpfade funktionieren auch unter `https://<user>.github.io/<repo>/`. Auf einer Userseite kann man zu den By-Account-Stats der verknüpften Accounts wechseln.

Nach dem Erzeugen müssen nur die geänderten Projektdateien und generierten Wrapped-Dateien committet und gepusht werden. `jsonreader.py` und `main.py` werden nicht von GitHub Pages ausgeführt.

## Champions-Quiz

Im Champions-Bereich kann man aus drei Champion-Karten den meistgespielten Champion erraten. Nach „Antwort auflösen“ werden Rang und Matchanzahl eingeblendet. Darunter stehen die Grundwerte und die vollständige Champion-Tabelle.
