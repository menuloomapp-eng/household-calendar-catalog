# Hearth pipeline: owner setup (Windows)

This folder holds the scripts that turn calendar requests into published calendars.
You run the importer on your own computer. The weekly refresh runs by itself on GitHub.
Everything here is free.

## One-time setup

1. **Install Python.** Go to python.org, download Python 3.12 or newer for Windows and run it.
   On the first screen, tick **"Add python.exe to PATH"**, then click Install Now.
2. **Install Git.** Go to git-scm.com, download Git for Windows and install it with the default choices.
3. **Get the catalog repo.** Open Command Prompt and run:

   ```
   cd %USERPROFILE%\Documents
   git clone https://github.com/menuloomapp-eng/household-calendar-catalog.git
   cd household-calendar-catalog
   ```

4. **Install the pipeline's packages.** In the same folder, run:

   ```
   py -m pip install -r pipeline\requirements.txt
   ```

5. **Create a GitHub token** (you do this yourself, on github.com):
   - Your picture (top right) > Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token.
   - Resource owner: `menuloomapp-eng`.
   - Repository access: **Only select repositories** > `household-calendar-catalog`. No other repo.
   - Permissions: **Issues: Read and write** and **Contents: Read and write**. Nothing else.
   - Pick an expiry date, click Generate, and copy the token.
6. **Save the token on your computer.** Use **Command Prompt** (not PowerShell, which keeps a history file):

   ```
   setx GITHUB_TOKEN "paste-your-token-here"
   ```

   Then **close Command Prompt and open a new one**. The token only shows up in new windows.
   Or: Start menu > "Edit environment variables for your account" > New > name `GITHUB_TOKEN`.
   Never put the token in a file in this repo, in an issue or in a message.

## Import new requests

Open Command Prompt in the catalog folder and run:

```
cd %USERPROFILE%\Documents\household-calendar-catalog
py -m pipeline.importer --dry-run
py -m pipeline.importer
```

`--dry-run` shows what would happen and changes nothing. The second command does the work:

- It pulls the latest catalog, reads every open issue labeled `calendar-request`, and builds each calendar.
- It saves the files under `docs\`, commits and pushes them.
- It closes each issue with a link to the published calendar.
- A request for a calendar that is already in the catalog is closed with the existing link.
- Two requests for the same calendar: the newer one is closed and points to the older one.

The first push may open a browser window to sign in to GitHub. That is normal.
Running the importer again is safe. Nothing is built twice.

Handle one issue only, and set its name and type:

```
py -m pipeline.importer --issue 12 --name "Maple Elementary 2027-28" --type school
py -m pipeline.importer --issue 15 --type auspicious --region <region code>
```

Types are `school`, `auspicious` and `other`.

## When an import fails

The issue stays open. It gets the label `import-failed` and a comment with the reason, for example
"PDF calendars cannot be imported automatically" or "The page has no clear list of dates".
The app keeps showing the request as still being worked on.

To add such a calendar by hand, make an .ics file yourself (for example, by typing the dates into
your own Google Calendar and exporting it), then run:

```
py -m pipeline.importer --add-file C:\path\to\calendar.ics --issue 15 --name "Oak Middle School 2027-28" --type school
```

This publishes your file and closes the issue. Calendars added by hand are marked `manual`
and the weekly refresh leaves them alone. Run the same command again to replace the file.

## Weekly refresh

`.github/workflows/refresh.yml` runs every Monday at 06:00 UTC on GitHub, for free.
It re-checks every source and republishes only the ones that changed.
If a source fails, the last good file stays published, the entry is marked `stale`,
and one issue called **Refresh failures** lists the problems. It closes itself when all is well.
You can also run it by hand: `py -m pipeline.refresh` (without a token it only prints failures).

## For developers

```
pip install -r pipeline/requirements.txt
ruff check pipeline
pytest pipeline
```

Code: `pipeline/pipeline/` (normalize, fetch, adapters, build, catalog, issues, importer, refresh).
Tests and fixtures: `pipeline/tests/`. `pipeline/tests/fixtures/normalize_vectors.json` is shared with the app; do not change it here alone.
