# Architecture

## Overview

```
 OFFLINE (run manually)                                   ONLINE (always on)
 ----------------------------------------------           -------------------------------
 Baseball Savant --CSV--> [pipeline] --writes--> SQLite --reads--> [API] --JSON--> [Browser]
                          download               file             FastAPI         frontend
                          clean
                          train / score
```

Scores are precomputed: the pipeline trains the model and ranks pitchers ahead of time and
stores the results, and the API only looks them up. The server therefore needs no pandas, no
downloads and no model training at request time, and keeps serving the last good data if the
pipeline fails.

## Components

### Pipeline
Python script (`pitchlab.pipeline`) that downloads, cleans, stores, builds features, trains and
scores. It runs and exits; each step is safe to re-run. Built so far: download, clean and store
(`python -m pitchlab.pipeline build`), the location and count features (`features.py`), the model
(`model.py`) and the pitcher scores (`score.py`), both run by `python -m pitchlab.train`. Not built
yet: pitch-type scores, the evaluation checks and 2027 scoring. Training is separate from scoring
new games: during the 2027 season the pipeline is re-run to add games and score them with the saved
final models.

### Storage
- **Raw downloads:** Parquet, one file per day under `data/raw/`. Compact, typed, and lets an
  interrupted download resume.
- **Cleaned pitches and derived results:** SQLite (`sqlite3` from the standard library). The
  pipeline is the only writer and the API only reads, so a server database is unnecessary. All SQL
  lives in `db.py`, with parameterized queries.

### API
FastAPI served by uvicorn. Read-only `GET` endpoints over the stored scores and evaluation
results (season rankings, per-pitcher arsenal, top pitches, pitcher search, evaluation). FastAPI generates
request validation and interactive docs (`/docs`) from type hints. CORS is enabled for the
frontend's origin.

### Frontend
Not built yet. The scope is small: a ranking table, an evaluation table and a pitcher detail
page (one line per pitch), all reading from the API.

### Tests and CI
`pytest`, run on every push by GitHub Actions (`.github/workflows/`).

## Pitch model

1. **Unit of analysis:** one row per pitch, for every cleaned regular-season pitch (about 6.4
   million over the nine seasons; see "Cleaning losses" in [data.md](data.md)). All pitchers are
   included, relievers too.
2. **Inputs:**
   - Categories: pitch type (never grouped into families), the pitcher's throwing hand, the
     batter's side, and the count (one of 12 values, 0-0 through 3-2).
   - Pitch measurements: velocity, spin rate, vertical break and horizontal break. Left-handed
     pitchers' horizontal break is mirrored (sign flipped) so arm-side movement has the same sign
     for both hands: negative for arm-side, positive for glove-side, as raw Savant shows it for
     right-handers.
   - Location: horizontal position at the plate, mirrored for left-handed batters so the same
     sign means "away from the batter" for both sides; and height as a share of that batter's
     strike zone (0 = bottom edge, 1 = top edge), so tall and short batters compare directly.
   - Not inputs: the batter's identity, base-out state, sequencing, age and workload.
3. **Label:** that pitch's run value. Run value is measured against the count the pitch was
   thrown in, so the count input lets the model learn that the same miss costs more in some
   counts than in others. A single pitch is noisy; with millions of rows the model learns the
   average value of a pitch in a given spot and count.
4. **Model:** a small PyTorch neural network.
   - Inputs: each category as a learned embedding (a small trainable vector per value); the
     numbers standardized with the training seasons' mean and standard deviation.
   - Network: two hidden layers of 32 units.
   - Training: mean squared error, Adam optimizer, mini-batches, and early stopping on a
     validation split taken from the training seasons. The random seed is drawn fresh each run,
     then logged and saved with the model.
   - Averaging: five networks are trained on the same seasons with different seeds, and a pitch's
     prediction is their average. The seed sets the starting weights, the batch order and which
     tenth is held aside, and single networks with the same error can rank pitchers noticeably
     differently.
   - Comparison: a baseline that predicts each pitch type's average run value in each count. The
     model must beat it.
   - Run: `pitchlab.train` scores every season with the other seasons' five networks, stores the
     pitcher scores, trains the five final networks, and prints each season's error (root mean
     squared error per pitch) next to the baseline's. Each network is saved under `data/models/`
     as it finishes and reused afterwards, so training happens once. The files are Python pickles,
     so only load ones you made yourself.
5. **Outputs:**
   - **Season re-centering:** before any score is computed, each season's average prediction is
     subtracted from every prediction in that season, so the average pitch scores zero, as it
     nearly does in actual results. Without it, predictions drift upward in later seasons. For
     2027 the average covers the games played so far, so scores shift as games are added.
   - **Pitch-type score:** the average predicted run value per 100 pitches of each pitch type a
     pitcher threw in a season (for the pitcher page and "top pitches").
   - **Cumulative pitcher score (main ranking):** the sum of the predicted run value of every
     pitch he threw. It rewards quality and workload.
   - **Rate score:** cumulative score per 100 of his pitches, for comparing quality alone.
   - **Gap:** actual run value minus the cumulative score.
   Rankings cover starters (at least 1,850 pitches in the season; counts in [data.md](data.md)).
   Per-pitch predictions are summed during scoring and not stored; only the per-pitch-type and
   per-pitcher results go into the database.

### Final model

The five networks that score 2027 are trained on every season from 2017 to 2026, with the same
inputs and training method, and saved with their seeds. They are frozen: no retraining during
2027, so no 2027 pitch is ever part of their training.

### Evaluation

- **Held-out seasons:** every score for 2017-2026 comes from a model trained on the other seasons
  only, so none of those pitches is scored by a model that saw its label.
- **Pitch level:** on held-out pitches, the error and correlation of predicted against actual run
  value, for the network and the pitch-type-and-count baseline.
  Single pitches are noisy, so the same comparison is also made per pitcher, season and pitch type
  (weighted by pitches).
- **Pitcher level:** Spearman rank correlation of pitcher scores with actual run value in the
  same season.
- **Stability:** correlation of a starter's score in one season with his score in the next,
  against the same correlation for his actual results.
- **Next season:** whether this season's score predicts next season's results better than this
  season's results do.
- **2027:** the final model's pitch-level error on 2027 pitches, against the pitch-type-and-count
  baseline built from 2017-2026.

### Limitations

- The batter's identity, base-out state, sequencing and defense are not inputs; they remain in the
  actual run value and show up in the gap.
- Location cannot tell a deliberate ball from a miss; the score credits or charges it either way.
- Arsenal depth and how pitches play off each other are not modeled.
- The cumulative score rewards workload; the rate score is shown alongside it.
- Pitch types are Savant's classifications, which changed over the years (see [data.md](data.md));
  rare types such as forkballs have few rows, so the model leans on their physical measurements.
- 2020 (60 games) is excluded. Whether tracking measurements are comparable across system changes
  has not been checked.
