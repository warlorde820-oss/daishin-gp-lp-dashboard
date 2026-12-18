# Changelog — Daishin PA Dashboard 2.0 foundation

## Added
- PA CRM tab with pipeline stages, interaction history fields, owner, next action, and evidence notes.
- Browser-local persistence for CRM records.
- CRM CSV export and JSON backup/import.
- GP–LP preliminary matching tab with transparent strategy/geography weighting and a verification checklist.
- Responsive layout for the new CRM form and matching panel.

## Preserved
- Original GP, LP, and APAC comparable records.
- Existing GP/LP pipeline views and filters.
- Existing bilingual toggle, PA plan, Excel export, news feed, fallback news, Python updater, and scheduled GitHub Actions workflow.

## Known limitations
- CRM data is stored only in the current browser profile/device; it is not a shared database.
- Matching is keyword-based and does not assess ticket size, capacity, mandate status, suitability, or investment willingness.
- New CRM/matching labels are currently English; the original dashboard's language toggle remains functional for the original tabs and their content.


## APAC fund-close archive enhancement
- PA Plan shows the 10 most recent APAC fund-close comparables.
- Excel export includes a dedicated full-history `APAC Fund Closes Database` worksheet.
- Added JSON import/backup controls to accumulate verified historical records; duplicate GP/fund pairs are skipped.
- Preserved the 7 recovered seed comparables; no unsupported records added.
- Archive edits/imports persist in browser localStorage and can be backed up/restored as JSON.

## Locale-aware CRM calendar and news-feed status
- Replaced the browser-native CRM date picker display with a locale-aware calendar: English month/day labels in English mode and Korean labels in Korean mode.
- Kept the stored/exported CRM date as ISO `YYYY-MM-DD` to preserve compatibility.
- Added the `data/news.json` feed update timestamp to the PA Market Outlook & News section when the feed supplies `updated_at`.
- Clarified in the dashboard that GitHub Actions refreshes `data/news.json` and the page reads that published feed.
