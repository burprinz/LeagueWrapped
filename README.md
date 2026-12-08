# League Wrapped

## Wrapped lokal erzeugen

1. Die privaten Riot-Match-JSON-Dateien außerhalb dieses Projektordners ablegen.
2. Die Spieler mit Name und PUUID sowie das gewünschte Jahr in `config.json` eintragen.
3. Im Projektordner ausführen:

```bash
python main.py --matches "C:/Pfad/zu/deinem/privaten/Match-Ordner"
```

Die fertigen Dateien werden unter `data/wrapped/` erzeugt. Die Roh-Matches werden nicht in den Projektordner kopiert.

## Auf GitHub Pages veröffentlichen

Nur den Projektordner mit `index.html`, den Python-Dateien, `config.json` und `data/wrapped/` pushen. `data/matches/` ist nicht erforderlich. GitHub Pages liefert die Spielerdateien anhand von `data/wrapped/manifest.json` aus.

Wenn mehrere Spieler in `config.json` stehen, zeigt das Hauptmenü eine Spielerauswahl. Der jeweilige Wrapped-Datensatz wird nach Auswahl geladen. Über „Spieler wechseln“ kann man jederzeit zurück zur Auswahl.

## Champions-Minispiel

Im Champions-Bereich kann man aus drei Champion-Karten den meistgespielten Champion erraten. Nach „Antwort auflösen“ werden Rang und Matchanzahl eingeblendet. Darunter stehen die Grundwerte und die vollständige Champion-Tabelle.

Die Python-Skripte werden nur lokal zum Erzeugen der JSON-Dateien benötigt. GitHub Pages führt kein Python aus.
