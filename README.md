# Hearth calendar catalog

This public repo holds the shared calendar catalog for **Hearth**, a free household calendar app.

- **`docs/`** is the GitHub Pages site the app reads:
  - `index.json` lists every calendar in the catalog.
  - `requests.json` shows the state of each calendar request.
  - `calendars/<id>.ics` are the published calendar files.
  - `app/` is a placeholder page for the app.
- **Requests** arrive as GitHub issues labeled `calendar-request`, filed from the app with the
  "Calendar request" issue form. Only the calendar link is needed.
- **`pipeline/`** is the Python code that imports requests (run by the owner) and refreshes
  sources every week (GitHub Actions). See [pipeline/README.md](pipeline/README.md).

Each calendar is built once and shared by everyone who asks for it.
