# MLB Pitcher Grading

Scores MLB pitchers from raw Statcast data. A model estimates what each pitch was worth, using its
type, velocity, spin, movement, location, count and the batter's side. The pitches are then added up
into a score for each pitcher. No premade pitch grades such as Stuff+ are used.

Every pitcher's pitches are used to train the model. The rankings cover only starters, meaning
pitchers with at least 1,850 pitches in a season (about 115 innings).

## How it works

**Results are measured in run value.** Run value is how much a pitch changed the number of runs
expected to score, seen from the pitcher's side. It already depends on the count. For example, a ball
in a 3-2 count costs more than a ball in a 0-0 count.

**One row per pitch.** For each pitch, the model is given:

- the pitch type
- which hand the pitcher throws with and which side the batter hits from
- the count
- velocity, spin rate, and vertical and horizontal break
- where the pitch crossed the plate, both side to side and as a height within that batter's strike
  zone

Pitch types are never grouped into families, so a splitter and a changeup stay separate. The model
learns to predict the run value of each pitch. One pitch on its own is mostly luck, but across
millions of pitches the model learns what a pitch like that is worth on average.

**The model.** The model is a small neural network built with PyTorch. Ten copies are trained, and
their predictions are averaged.

- **Why average several:** each copy starts from different random values. Copies that are equally
  accurate can still rank pitchers quite differently, and averaging them gives steadier rankings.
- **Why ten:** comparing separate groups of networks, a starter's rank typically differs by about 6
  places between single networks, and by about 3 places between averages of five. Each added network
  helps less than the one before, so ten is a practical stopping point between steadier rankings and
  training time.

The average has to predict better than a simple baseline, which is the average run value of each
pitch type in each count.

**Pitchers are ranked by their pitches.** Three numbers are shown:

- **Total score (the main ranking):** the predicted run value of every pitch the pitcher threw in a
  season, added together. It rewards both quality and workload.
- **Rate score:** the total score per 100 pitches.
- **Gap:** actual run value minus the total score. It shows whether the results were better or worse
  than the pitches.

Before anything is added up, the predictions are adjusted so that the average pitch in each season
scores zero.

**What the scores mean.** The scores describe pitches that have already been thrown, based on what
similar pitches were worth on average. They are not forecasts. The models learn from every season
from 2017 to 2026 and then score those same seasons. This means the scores have not been tested on
pitches the models had never seen.

**The 2027 season.** After training, the models are frozen. They score 2027 pitches as games are
played and are not trained again, so every 2027 pitch is new to them.

The rest of the system (download, storage, API and website) is described in
[docs/architecture.md](docs/architecture.md).

## Limitations

- The model does not know who the batter is, what was thrown before, how many runners are on base or
  how many outs there are, or how good the defense is. These still affect actual results, so they
  show up in the gap and not in the score.
- Location cannot tell a ball thrown on purpose from a miss. The score judges the location either
  way.
- The number of different pitches a pitcher can throw is not measured directly. An extra pitch only
  raises the total score if that pitch is good on its own.
- The total score rewards workload. A great pitcher who missed time ranks lower, and the rate score
  shows that case.
- Pitch types are labeled by Baseball Savant, and the labels have changed over the years. See
  [docs/data.md](docs/data.md).

## Status

Phase 1 is finished: all nine seasons (2017-2019 and 2021-2026) are downloaded, cleaned and stored.
Phase 2 is in progress.

| Phase | Scope                                          | State       |
|-------|------------------------------------------------|-------------|
| 1     | Data: download, clean, store, CI               | Finished    |
| 2     | Pitch model, pitcher scores                    | In progress |
| 3     | Backend: FastAPI over the stored scores        | Not started |
| 4     | Frontend, deployment                           | Not started |

## Documentation

- [Architecture](docs/architecture.md): the parts of the system and the pitch model
- [Data](docs/data.md): data source, columns, units, pitch types, season coverage and known problems

## Setup

Requires Python 3.13.

```powershell
git clone https://github.com/DaneWolfe/mlb-pitcher-grading.git
cd mlb-pitcher-grading
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell. On macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

`pip install -e ".[dev]"` installs the project's own package, `pitchlab` (the code in
`src/pitchlab/`), plus pytest for the tests. `requirements.txt` lists the exact package versions of a
setup that is known to work.

## Usage

```powershell
python -m pitchlab.pipeline build              # every season: 2017-2019 and 2021-2026
python -m pitchlab.pipeline build --year 2025  # one season
python -m pitchlab.train                       # train the models and score the pitchers
```

### Build the data

For each season, `build` downloads every day from March 15 to October 10 from Baseball Savant into
`data/raw/`, one file per day. It then cleans the pitches (see [docs/data.md](docs/data.md)) and
stores them in `data/pitches.db`, a SQLite database.

If a run stops, start it again. Days already downloaded are skipped, and pitches already stored are
not added twice.

The first full build sends about 1,900 requests and pauses 1.1 seconds after each one, so the pauses
alone take about 35 minutes. With all nine seasons, `data/raw/` is about 0.3 GB and `pitches.db` is
about 0.9 GB.

### Train and score

`train` does four things:

1. Trains ten models on every season.
2. Scores every pitch with their average.
3. Saves the pitcher scores in `data/pitches.db`.
4. Prints the average's error next to the baseline's error. Both are measured on pitches the models
   trained on.

Each model is saved in `data/models/` as soon as it finishes, and later runs reuse it. If a run
stops, start it again. After changing the data or the model, delete `data/models/` to train from
scratch.

The saved models are Python pickle files. Loading a pickle can run hidden code, so only load files
you made yourself.

## License

The code is released under the [MIT License](LICENSE). The license does not cover the data.

## Data and attribution

Data comes from [Baseball Savant](https://baseballsavant.mlb.com/). This project is not affiliated
with or endorsed by MLB or Baseball Savant.
