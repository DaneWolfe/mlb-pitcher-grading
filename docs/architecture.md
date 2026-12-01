# Architecture

## Overview

```
 OFFLINE (run by hand)                                    ONLINE (always on)
 ----------------------------------------------           -------------------------------
 Baseball Savant --CSV--> [pipeline] --writes--> SQLite --reads--> [API] --JSON--> [Browser]
                          download               file             FastAPI         frontend
                          clean
                          train / score
```

All scores are calculated ahead of time and saved. The API only looks them up. This means the server
does no downloading, training or data processing when someone visits. If an update fails, the server
keeps showing the last good data.

## Parts

### Pipeline

The pipeline is the set of Python scripts that prepare everything. Each script runs, finishes and can
safely be run again.

| Step                          | Code                      | Command                           |
|-------------------------------|---------------------------|-----------------------------------|
| Download, clean and store     | `ingest.py`, `clean.py`, `db.py` | `python -m pitchlab.pipeline build` |
| Add the location and count    | `features.py`             | (used by training)                |
| Train the models              | `model.py`                | `python -m pitchlab.train`        |
| Score the pitchers            | `score.py`                | `python -m pitchlab.train`        |

Not built yet: scores for each pitch type, and scoring the 2027 season.

Training is separate from scoring new games. During 2027, the pipeline will be run again to add new
games and score them with the saved models.

### Storage

- **Raw downloads:** one Parquet file per day in `data/raw/`. Parquet is a compact file format that
  remembers each column's type. Saving by day lets a stopped download continue where it left off.
- **Cleaned pitches and results:** a SQLite database, which is a single file. Only the pipeline
  writes to it and the API only reads it, so a database server is not needed. All database code is in
  `db.py`, and values are passed to queries separately from the query text.

### API

Not built yet. It will use FastAPI and be served by uvicorn. It will only read the saved scores:
season rankings, each pitcher's pitches, the best pitches, and pitcher search. FastAPI checks
incoming requests and creates an interactive help page at `/docs`. The website will be allowed to
call it from its own address (this setting is called CORS).

### Frontend

Not built yet. It is small: a ranking table and a page for each pitcher with one line per pitch type.
Both get their data from the API.

### Tests and checks

GitHub Actions runs two checks on every push: the tests (`pytest`) and a security scan (Bandit). The
setup is in `.github/workflows/`.

## Pitch model

### What goes in

The model looks at one pitch at a time. It learns from every cleaned regular-season pitch, about 6.4
million over nine seasons, from starters and relievers alike. See "Cleaning losses" in
[data.md](data.md) for what gets removed.

| Input | Details |
|---|---|
| Pitch type | Never grouped into families |
| Pitcher's throwing hand | Left or right |
| Batter's side | Left or right |
| Count | One of 12 values, from 0-0 to 3-2 |
| Velocity and spin rate | As measured |
| Vertical and horizontal break | For left-handed pitchers, horizontal break is flipped. Movement toward the pitcher's arm side is then negative for both hands, and movement away from it is positive |
| Side-to-side location | Flipped for left-handed batters, so a positive value always means away from the batter |
| Height | Position within that batter's strike zone: 0 is the bottom edge and 1 is the top edge. This lets tall and short batters be compared |

The model does not see the batter's identity, runners and outs, earlier pitches, or the pitcher's age
and workload.

### What it predicts

The model predicts each pitch's run value. Run value is measured against the count the pitch was
thrown in, so knowing the count lets the model learn that the same miss costs more in some counts
than in others. One pitch on its own is mostly luck. With millions of pitches, the model learns the
average value of a pitch in a given spot and count.

### How it is built and trained

- **Network:** two hidden layers of 32 units each.
- **Preparing inputs:** each category (such as pitch type) is turned into a few numbers that the
  model learns, called an embedding. The measurements are rescaled using their average and spread in
  the training data.
- **Training:** the model reads pitches in batches of 1,024 and adjusts itself to shrink the squared
  error, using the Adam method with a learning rate of 0.001. A random tenth of the pitches is set
  aside. Training stops when the error on that tenth has not improved for 10 full passes through the
  data.
- **Random seed:** each run draws a new random number that controls the starting values, the order of
  the pitches and which tenth is set aside. It is saved with the model.
- **Settings:** the layer size, batch size, learning rate and stopping rule are common starting
  values. They have not been tuned or compared with other values.

### Why ten networks

Ten networks are trained, differing only in their random seed. A pitch's prediction is the average
of all ten.

Networks that are equally accurate can still rank pitchers quite differently, and averaging them
makes the rankings steadier. Each added network helps less than the one before:

| Networks averaged | Typical difference in a starter's rank between two separate groups | How it was found |
|---|---|---|
| 1 | About 6 places | Measured |
| 5 | About 3 places | Measured |
| 10 | About 2 places | Estimated |

The measurements compare the ten trained networks with each other, over the starters of all nine
seasons. The figure for ten is estimated, because measuring it would need a second group of ten. Ten
is a practical stopping point between steadier rankings and longer training time.

### Checking the model

The model is compared with a baseline that predicts the average run value of each pitch type in each
count. The model must have a smaller error than the baseline. Error here is the root mean squared
error per pitch, which is the typical size of a miss.

`pitchlab.train` trains the ten networks, scores every pitch, saves the pitcher scores and prints
both errors. Each network is saved in `data/models/` as soon as it finishes and is reused afterwards,
so training only happens once. The saved files are Python pickles. Loading a pickle can run hidden
code, so only load files you made yourself.

### Scores

First, each season's average prediction is subtracted from every prediction in that season. The
average pitch then scores zero, which is close to what happens in actual results. Without this step,
predictions creep upward in later seasons. For 2027, the average covers the games played so far, so
scores will shift as games are added.

| Score | Meaning |
|---|---|
| Total score (main ranking) | The predicted run value of every pitch the pitcher threw, added together. It rewards both quality and workload |
| Rate score | The total score per 100 pitches, for comparing quality alone |
| Gap | Actual run value minus the total score |
| Pitch-type score (not built yet) | The average predicted run value per 100 pitches of one pitch type |

Rankings cover starters, meaning at least 1,850 pitches in a season. See [data.md](data.md) for how
that number was chosen. Predictions for single pitches are added up and not saved. Only the results
for each pitcher and pitch type are stored.

### What the scores can show

- **2017-2026:** the networks score the same pitches they learned from. The scores describe what
  pitches like these were worth. They are not forecasts, and they have not been tested on pitches the
  networks had never seen.
- **2027:** the networks are frozen and not trained again, so every 2027 pitch is new to them. Their
  scores can then be compared with what happens.

### Limitations

- The batter's identity, runners and outs, earlier pitches and defense are not inputs. They still
  affect actual results, so they show up in the gap.
- Location cannot tell a ball thrown on purpose from a miss. The score judges the location either
  way.
- How many pitches a pitcher has, and how those pitches work together, are not modeled.
- The total score rewards workload, so the rate score is shown next to it.
- Pitch types are labeled by Baseball Savant, and the labels have changed over the years (see
  [data.md](data.md)). Rare types such as forkballs have few examples, so the model relies mostly on
  their measurements.
- The 2020 season (60 games) is left out. Nobody here has checked whether measurements can be
  compared across changes to the tracking system.
