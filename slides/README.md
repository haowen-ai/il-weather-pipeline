# Slides

`illinois_weather_deck.pptx` is the final presentation: 11 slides for a
12-minute talk including the live demo. It uses the Northwestern "2 Facets"
template's backgrounds and is 4:3 like the template. Speaker notes on every
slide give the speaker and a target time.

To present from Google Slides: *File → Import slides* (or upload the `.pptx`
to Drive and open it with Google Slides). Charts are native PowerPoint charts,
so they stay editable after the import.

## Teammate slides

Slides 3–5 carry a **DRAFT** tag naming who owns them. The bullets and numbers
there are drafted from the Technical Design and the current `ops` tables. The
owner should confirm or replace them and then delete the tag. The speaker notes
on each of those slides list what to cover.

| Slide | Owner |
|---|---|
| 3. Architecture | Haowen, Hyejin |
| 4. Ingestion and SQL | Teresa, Shihyun |
| 5. Run metrics and quality | Haowen, Hyejin |

## Rebuilding

The findings slides are generated from the database, so the numbers match
`notebooks/eda.ipynb`. With the stack running and the notebook's `ilwx`
environment (see `notebooks/README.md`):

```
pip install python-pptx pillow        # only needed once
python slides/make_data.py            # writes slides/data/findings.json
cd slides && npm install && npm run build
```

`make_data.py` reads the database as the read-only `weather_reader` role and
uses complete days only. `build_deck.js` writes the deck from that JSON and the
images in `assets/`. Rebuilding overwrites `illinois_weather_deck.pptx`, so make
edits that should survive a rebuild in `build_deck.js`; once teammates start
editing the deck in Google Slides, treat the Google copy as the source.

To build new slides for the Google deck without replacing the repo's `.pptx`,
write the deck somewhere else and import just those slides in Google Slides
(*File → Import slides*):

```
DECK_OUT=/tmp/preview.pptx npm run build
```

The two diagrams in `assets/` are renders of `docs/img/architecture.svg` and
`docs/img/dag.svg`.
