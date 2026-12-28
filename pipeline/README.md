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

If the issue also has the label `submitted-anyway`, the app user pressed **Submit anyway**: the app
could not find a calendar at that link either. Look at the link yourself. If it is a PDF or a page with
dates, follow the next section. If it has no calendar at all, close the issue.

## When the request is a PDF or a page the script can't read

You put the dates in a spreadsheet, check them, and the importer publishes them.

1. **Get the dates.** If the link is a PDF, open it in your browser and save it, for example to
   `%USERPROFILE%\Downloads\school.pdf`. If it is a web page, skip to step 3 and type the dates in.
2. **Make a draft.** In Command Prompt, in the catalog folder, run (use the school year of the calendar):

   ```
   py -m pipeline.pdf_to_csv %USERPROFILE%\Downloads\school.pdf %USERPROFILE%\Downloads\school.csv --school-year 2026-2027
   ```

   It prints how many dates it found and the lines it could not place. It never overwrites a file
   that already exists (add `--force` if you really want that). If the draft looks poor, try again
   with `--mode plain` or `--mode layout` and a new file name.
3. **Fix the draft in Excel.** Open `school.csv` in Excel. Each row is one event:
   - `date`: the day, like `2026-09-03` or `9/3/2026`.
   - `end_date`: the last day, only for events longer than one day (Winter Break). Leave empty otherwise.
   - `title`: the event name.
   - `source_line`: the text it came from. It is only there to help you check, and is ignored later.

   Check every row against the PDF. The PDF's text often comes out mixed up, so fix wrong dates or
   titles, delete rows that are not events, and add rows it missed. Keep row 1 (the headings).
   Save with **File > Save As > CSV UTF-8 (Comma delimited) (*.csv)**. Click **Keep current format** if asked.
   To start from nothing, make a sheet with the headings `date`, `end_date`, `title` in row 1.
4. **Publish it.** Use the issue number from GitHub:

   ```
   py -m pipeline.importer --add-csv %USERPROFILE%\Downloads\school.csv --issue 15 --name "Oak Middle School 2026-27" --type school
   ```

   Add `--dry-run` first to see the number of events without changing anything.
   If a row has a problem, nothing is published and it tells you the row number (the same number Excel shows).
   Fix that row, save, and run the command again.

This publishes the calendar and closes the issue. Calendars added by hand are marked `manual`
and the weekly refresh leaves them alone. Run the same command again to replace the calendar.

If you already have an .ics file (for example, exported from your own Google Calendar), use
`--add-file C:\path\to\calendar.ics` instead of `--add-csv`.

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

Code: `pipeline/pipeline/` (normalize, fetch, adapters, build, catalog, issues, importer, refresh,
csv_import, pdf_to_csv).
Tests and fixtures: `pipeline/tests/`. `pipeline/tests/fixtures/normalize_vectors.json` is shared with the app; do not change it here alone.
