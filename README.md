# Civil Procedure Rules PDF library

Every Civil Procedure Rules Part, practice direction and pre-action protocol as a searchable PDF, plus the statute sections they are read with.
Checked against the official pages every morning. No AI is used: the words are read from the official source and never retyped.

**Live:** https://justicemindsdev.github.io/cpr-pdf-library/

| File | What it holds |
|---|---|
| `INDEX.csv` | One row per rule or paragraph: its words, a link to the place on the official page, and a link to the page of the PDF |
| `CHANGES.csv` | Every change found: date found, rule, old words, new words, both links |
| `CHECKS.csv` | One row per check, including anything that could not be read |
| `DOCUMENTS.csv` | One row per PDF, with its SHA-256 |
| `pdf/` | The PDFs |
| `editions/` | The first edition, 19 October 2026 |
| `SOURCES.csv` | Statute sections and GOV.UK guidance pages. To add one, add a row |

## How it is kept accurate

- Each PDF is searched for the words of its source page before it is saved. If any are missing, the update stops.
- If an official page that was read before can't be read, nothing is changed that day.
- Statute pages are legislation.gov.uk's own PDF pages, unchanged, inside our frame.
- Statute is read by `acts_refresh.py`, not by the daily run, because legislation.gov.uk does not answer GitHub. `ACTS.csv` gives the date each section was read and last checked.
- A page published at two official addresses is held once.
- Raised footnote numbers are bracketed in the searchable words, so "Act 1990" with note 2 reads `Act 1990[2]`. The PDFs show them as the official page does.
- The changes register starts from a capture made on 26 November 2026.

Independent publication by Justice Minds Forensic Intelligence Ltd, not an official one. Contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/). Check the linked official page before relying on a rule.
