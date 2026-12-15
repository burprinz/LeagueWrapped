# League Wrapped

## Generate Wrapped data locally

`main.py` reads Riot account files and match JSON files from the configured folders. The defaults are:

- Accounts: `F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\accounts`
- Matches: `F:\Dokumente\Workspaces\IntelliJIDEA\LuisKunsBot_v2\src\main\resources\leagueData\matches`
- Account groups: `data/zweitaccounts.txt`

Each account group uses one line in the format `PlayerName:Account#Tag,Account#Tag`. Matching ignores case and whitespace. Accounts that are not assigned to a group appear as separate By User entries. Unmatched accounts are reported when the script runs.

```bash
python main.py
```

Use `--accounts`, `--matches`, `--account-groups`, `--config`, and `--output` to override the input and output paths. Raw match data is not copied into this project.

## Output structure and GitHub Pages

The script writes JSON files to `data/wrapped/`. `index.html` reads the manifest and lists users on the landing page. Profiles open through query routing, with the type and ID in the URL:

```text
index.html (landing page and profile query routes)
data/wrapped/manifest.json
data/wrapped/players/*.json
data/wrapped/users/*.json
```

GitHub Pages serves these files without a server. Query URLs continue to use the same `index.html`, so reloads and bookmarks work without a 404 fallback. Relative data paths also work under `https://<user>.github.io/<repo>/`. A user Wrapped can link to the By Account stats for its linked accounts.

After generating the data, commit and push the changed project files and generated Wrapped files. GitHub Pages does not run `jsonreader.py` or `main.py`.

## Champions quiz

In the Champions section, guess the most played champion from three champion cards. Select **Reveal answer** to see the rank and match count. The champion summary and full champion table appear below.
