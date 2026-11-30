# Slides

`illinois_weather_deck.pptx` is the final presentation for 30 Nov 2026: 14
slides for a talk of about 10 minutes including the live demo. It is an export
of the team's Google Slides deck, which is the source of truth; if the Google
deck changes, export it again (*File → Download → Microsoft PowerPoint*) and
replace this file. Every slide has speaker notes.

| Slides | Content |
|---|---|
| 1–3 | Title, agenda, the data |
| 4–6 | Architecture; ingestion and SQL; run metrics and quality |
| 7–11 | Findings |
| 12 | Live demo |
| 13–14 | What we learned; questions |

In the export the charts are pictures, not editable charts. To change a chart,
edit it in the Google deck or rebuild it as below.

## Draft deck

`build_deck.js` generated the first version of the deck and the findings
slides. It writes `draft_deck.pptx` (not committed), so it never overwrites
the final deck. The draft does not include edits made only in Google Slides:
the teammates' slides, the agenda and the closing slides differ.

The findings numbers come from the database, so they match
`notebooks/eda.ipynb`. With the stack running and the notebook's `ilwx`
environment (see `notebooks/README.md`):

```
pip install python-pptx pillow        # only needed once
python slides/make_data.py            # writes slides/data/findings.json
cd slides && npm install && npm run build
```

`make_data.py` reads the database as the read-only `weather_reader` role and
uses complete days only. Rerunning it picks up newer data, so counts such as
city-hours will be higher than on the final slides.

To add a rebuilt slide to the Google deck, use *File → Import slides* and pick
just that slide from `draft_deck.pptx`. `DECK_OUT=/path/to/file.pptx npm run build`
writes the draft somewhere else.

The two diagrams in `assets/` are renders of `docs/img/architecture.svg` and
`docs/img/dag.svg`.
