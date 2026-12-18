# Daishin PA Dashboard 2.0 — Option B foundation

This package builds on the uploaded December 17, 2026 dashboard snapshot. It preserves the existing single-page application, GP/LP research records, APAC fundraising comparables, bilingual interface, Excel export, and daily news workflow.

## Preserved source data

- 98 Global GP records (embedded in `index.html`)
- 50 Korean institutional LP records (embedded in `index.html`)
- 7 APAC fundraising comparables (embedded in `index.html`)
- Existing `data/news.json`, `scripts/update_news.py`, and GitHub Actions workflow

## Added in this release

### 1. PA CRM

- Track a GP through target identification, research, outreach, meetings, due diligence, proposal, mandate negotiation, signed mandate, fundraising, hold, or closed status.
- Capture contact/role, last interaction, next action, owner, and evidence/notes.
- Edit and delete CRM entries.
- Persist CRM entries in the current browser's `localStorage`.
- Export CSV or download/import a JSON backup.

**Important:** CRM records are browser-local. They are not automatically synchronized to GitHub or other users/devices. Download a backup regularly. Do not enter confidential personal information or sensitive deal information into a public deployment.

### 2. Preliminary GP–LP matching

- Select one GP and one Korean LP.
- Display a transparent text-fit indicator using recorded strategy overlap (70%) and broad global/Asia exposure indication (30%).
- Display the source fields and mandatory verification checklist.

**Important:** This is only a preliminary screening aid. It does not establish LP capacity, live mandate, eligibility, willingness, decision authority, or investment interest. Ticket size, pacing, commitments, existing relationships, and restrictions are deliberately not inferred. Verify directly before outreach.

## Run locally

Open `index.html` in a modern browser. The GP/LP database and dashboard render client-side. The news panel attempts to load `data/news.json`; if unavailable, the existing fallback news is used.

## Deploy to GitHub Pages

1. Keep a copy of the previous repository version.
2. Extract this ZIP into the repository root, preserving `.github/`, `data/`, and `scripts/`.
3. Review the changes and commit them to the intended branch (currently `main` in the prior snapshot).
4. Push to GitHub; GitHub Pages should publish the updated `index.html` according to the repository's existing Pages configuration.
5. Open the published site and test both new tabs. Create a test CRM record, export a backup, refresh the page, and verify the record remains.

## Validation performed

- JavaScript syntax checked with `node --check`.
- Confirmed the package retains 98 GP, 50 LP, and 7 comparable records.
- This package has not been deployed to GitHub and has not been tested against live external news feeds in a browser session.

## Next Option B increments

1. Move embedded GP/LP datasets into versioned JSON files while preserving all fields and IDs.
2. Add structured mandate fields (fund, strategy, target size, fundraising stage, timing, PA appointment status, evidence URL/date).
3. Add a research-backed LP capacity and relationship workflow with source/date provenance.
4. Improve news-feed monitoring, error reporting, and duplicate/source validation.
5. Add a GP-to-multiple-LP shortlist and LP-to-multiple-GP view after the underlying mandate fields are structured.


## APAC Fund Closes archive (added in this update)

- The PA Plan screen displays up to the 10 most recent APAC fund-close records.
- The Excel export now includes a separate **APAC Fund Closes Database** worksheet containing the full accumulated archive, not only the 10 on-screen records.
- The recovered source supplied 7 initial comparable records. No additional closes have been fabricated.
- Use **Import Fund Archive** to append verified records from a JSON file. The JSON may be a plain array or an object with a `records` or `items` array. Each record uses: `GP / Manager`, `Fund / Strategy`, `Reported Size`, `Close Status / Timing`, `PA Implication`, `Source`, `Owner`, `Next Research Step`. Duplicate GP + Fund pairs are skipped.
- Use **Backup Fund Archive** to save the current accumulated records as JSON.
- The browser stores imported/edited archive data in localStorage. It is therefore local to that browser/device; back it up regularly and import the JSON backup on another device. The checked-in `data/apac_fund_closes.json` is the 7-record recovered seed, not a live cloud database.

### Recent maintenance update
- PA Market Outlook & News reads `data/news.json` at page load with a cache-busting query parameter. The repository workflow `.github/workflows/daily-market-news.yml` is scheduled for 07:00 Korea time (22:00 UTC) and can also be run manually through GitHub Actions. If the feed is empty/unavailable, the page shows fallback items; those fallback items are not proof of a successful daily refresh.
- The news panel displays the feed's `updated_at` timestamp when present.
- PA CRM Last interaction uses an in-page calendar whose month and weekday labels switch between English and Korean with the dashboard language. The stored date remains ISO `YYYY-MM-DD`.
