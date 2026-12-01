# Data

What the project downloads, what it keeps, and what the data looks like. Most sections answer a
question that shaped a design choice. The numbers come from two places, and each section says which:

- **Sample days:** a single day's download, looked at during planning, before full seasons had been
  downloaded. They show patterns, not season totals.
- **Full seasons:** the downloaded 2017-2019 and 2021-2026 seasons. 2020 is left out.

## Source

Statcast is MLB's system that measures every pitch (speed, spin, movement) and every play. Baseball
Savant is MLB's public website for that data. Its search page can return one row per pitch as a CSV
file from a web address. It is the same request the site's "Download CSV" button makes:

```
https://baseballsavant.mlb.com/statcast_search/csv
  ?all=true&hfGT=R%7C&hfSea=2026%7C&player_type=pitcher
  &game_date_gt=2026-09-01&game_date_lt=2026-09-01&type=details
```

This is a single address, split over several lines here to make it readable. The part `hfGT=R%7C`
limits it to regular-season games.

A sample request for 2026-09-01 returned 4,681 rows and 119 columns, about 3.2 MB. Pitch type, speed,
spin and movement were blank on 11 rows (0.2%). The pitch codes present were FF, SI, CH, SL, ST, CU,
FC, FS, KC, EP and SV.

A season has 179 to 185 days with games, and each day is 2-3 MB of raw CSV. Only the kept columns
(below) are saved, as Parquet files. All nine seasons take about 0.3 GB.

The pipeline requests one day at a time and pauses 1.1 seconds after each request. A day that fails is
tried up to 3 times, waiting longer each time. These settings are in `config.py`.

Still unknown:

- The most rows one request can return. The limit is thought to be 25,000, and one day is far below
  that.
- Savant's rate limits and terms of use have not been reviewed. The 1.1-second pause is a cautious
  guess, not a known limit.

## Columns used

| Column              | Unit / type | Notes                                                       |
|---------------------|-------------|-------------------------------------------------------------|
| `game_date`         | date        |                                                             |
| `game_pk`, `at_bat_number`, `pitch_number` | whole number | Together they identify one pitch |
| `game_type`         | text        | `R` = regular season                                        |
| `pitcher`           | whole number | MLB player id                                              |
| `player_name`       | text        |                                                             |
| `p_throws`          | `L` / `R`   | The hand the pitcher throws with                            |
| `pitch_type`        | text        | Pitch code (see "Pitch types")                              |
| `release_speed`     | mph         |                                                             |
| `release_spin_rate` | rpm         |                                                             |
| `pfx_x`             | **feet**    | Horizontal movement. Its sign depends on the pitcher's hand (below) |
| `pfx_z`             | **feet**    | Vertical movement                                           |
| `stand`             | `L` / `R`   | The side the batter hit from on this pitch (a switch hitter's side changes) |
| `balls`, `strikes`  | whole number | Count before the pitch: balls 0-3, strikes 0-2             |
| `plate_x`           | **feet**    | Side-to-side position as the pitch crossed the front of the plate. 0 is the middle, and positive is toward first base (below) |
| `plate_z`           | **feet**    | Height above the ground at the plate                        |
| `sz_top`, `sz_bot`  | **feet**    | Top and bottom of this batter's strike zone, recorded for each pitch |
| `description`       | text        | Result of the pitch (ball, called_strike, swinging_strike, foul, hit_into_play, ...) |
| `events`            | text        | Result of the at-bat, on its last pitch (strikeout, field_out, single, home_run, ...) |
| `bb_type`           | text        | Type of batted ball: ground_ball, fly_ball, line_drive, popup |
| `delta_pitcher_run_exp` | runs    | How much this pitch changed expected runs, from the pitcher's side (below) |

The three text columns `description`, `events` and `bb_type` were only looked at in the 2026-09-01
sample, to check what run value measures (see "Run value"). The pipeline does not keep them, so the
saved daily files do not contain them.

Savant also has a `zone` column (a zone number from 1 to 14). It is not kept, because it can be worked
out from `plate_x`, `plate_z` and the zone edges.

**Which direction is positive for `plate_x`:** toward first base, which is the catcher's right. The
stored pitches confirm it:

- The average `plate_x_in` is +2.2 for right-handed batters and -1.9 for left-handed batters, because
  pitchers throw away from the batter more often than inside.
- Right-handed pitchers' sliders and cutters, which move away from their throwing arm, cross the
  plate at an average `plate_x_in` of +5.1 and +4.5 inches. Their sinkers average -2.6.
- Left-handed pitchers show the mirror image.

`features.py` relies on this when it flips the location for left-handed batters.

Checks on the location and count columns, over all nine seasons:

- Only 210 pitches, all in 2021, were missing the location and strike zone (see "Cleaning losses").
- `balls` and `strikes` were never outside 0-3 and 0-2.
- Still to do: confirm that run value depends on the count. A ball in a 3-2 count should average far
  lower than a ball in a 0-0 count. Savant calculates run value using the count, but this has not been
  checked here, and the saved files do not record whether a pitch was a ball.

## Pitch types

These are kept (`PITCH_TYPES` in the code). Each stays separate and is never grouped into a family.

| Code | Pitch            |   | Code | Pitch         |
|------|------------------|---|------|---------------|
| `FF` | Four-seam        |   | `CU` | Curveball     |
| `SI` | Sinker           |   | `KC` | Knuckle curve |
| `FC` | Cutter           |   | `CH` | Changeup      |
| `SL` | Slider           |   | `FS` | Splitter      |
| `ST` | Sweeper          |   | `FO` | Forkball      |
| `SV` | Slurve           |   |      |               |

- **Renamed:** `CS` (slow curve) becomes `CU`. This happens before the other codes are filtered out.
- **Removed:** `KN` (knuckleball), `EP` (eephus), `SC` (screwball), `PO` (pitchout), `FA` (other),
  any other code not in the table (such as intentional or automatic balls), and pitches with no type.
- `SV` and `FO` are rare, at 2 to 39 and 0 to 5 pitches per day in the sample days below, so they
  make up very few rows.

**Sample days.** One June day from each of three seasons, all regular-season pitches. They were used
to see which codes appear, how rare `SV` and `FO` are, and how the share of sweepers changes. One day
is a small sample, so it shows a pattern and not season totals.

| Day        | Pitches | `ST` (sweeper)  | `SV` | `FS` | `FO` | `CS` | Removed codes seen   |
|------------|---------|-----------------|------|------|------|------|----------------------|
| 2019-06-15 | 4,399   | 20 (0.5%)       | 2    | 108  | 0    | 1    | `PO`                 |
| 2022-06-15 | 4,419   | 136 (3.1%)      | 39   | 21   | 0    | 0    | `EP`, `FA`, `KN`     |
| 2023-06-15 | 3,120   | 206 (6.6%)      | 24   | 106  | 5    | 0    | `SC`, `PO`           |

The share of sweepers rose sharply. Part of that is real, since the pitch became popular. Older
seasons may also label some sweepers as sliders (`SL`), and these counts cannot tell the two causes
apart.

**Full seasons.** The three rarest or fastest-changing types, from the cleaned pitches:

| Season | Sweeper share | Slurves (`SV`) | Forkballs (`FO`) |
|--------|---------------|----------------|------------------|
| 2017   | 0.54%         | 1,913          | 243              |
| 2018   | 0.82%         | 1,658          | 83               |
| 2019   | 1.02%         | 2,413          | 35               |
| 2021   | 2.36%         | 2,846          | 0                |
| 2022   | 4.52%         | 3,286          | 0                |
| 2023   | 6.53%         | 3,042          | 766              |
| 2024   | 7.43%         | 3,621          | 150              |
| 2025   | 7.75%         | 3,540          | 750              |
| 2026   | 8.37%         | 3,212          | 451              |

### Splitters and changeups

Splitters and changeups are kept as separate types. This table checks whether the measurements alone
can tell them apart, or whether the pitch type label is needed. It uses the `CH` and `FS` pitches
from the 2019 and 2023 sample days (the 2022 day had only 21 splitters).

Vertical break is `pfx_z` in inches. Arm-side break is `pfx_x` in inches, flipped for left-handers so
both hands point the same way. Negative means toward the pitcher's arm side (see "Horizontal movement
sign" below).

| Day        | Type | Pitches | Speed (mph) | Spin (rpm) | Vertical break (in) | Arm-side break (in) |
|------------|------|---------|-------------|------------|---------------------|---------------------|
| 2019-06-15 | `CH` | 508     | 85.1        | 1,709      | 7.1                 | -13.7               |
| 2019-06-15 | `FS` | 108     | 85.3        | 1,400      | 3.6                 | -10.6               |
| 2023-06-15 | `CH` | 249     | 85.6        | 1,763      | 6.5                 | -12.9               |
| 2023-06-15 | `FS` | 106     | 87.2        | 1,459      | 3.7                 | -12.3               |

What it shows:

- Speed is nearly the same for both (85.1 and 85.3 mph in 2019, 85.6 and 87.2 mph in 2023).
- Arm-side break is a similar size in 2023 (-12.9 and -12.3 inches).
- Spin and vertical break differ on both days. Splitters have about 300 rpm less spin and about half
  the vertical break (3.6 against 7.1 inches in 2019, 3.7 against 6.5 in 2023).

So spin and vertical break usually separate the two pitches, while speed and arm-side break do not.
Where the measurements overlap, only the label separates them, which is why pitch type is a model
input. These are two days with 106 to 108 splitters each, so they show patterns and not season
averages.

### Horizontal movement sign

On 2026-09-01 (the sample request in "Source"), four-seam fastballs averaged -0.65 feet for
right-handed pitchers (991 pitches) and +0.69 feet for left-handed pitchers (540 pitches). The two
hands have opposite signs, so one of them must be flipped before horizontal movement is compared.

### Run value

`delta_pitcher_run_exp` is how much a pitch changed the number of runs expected to score, from the
pitcher's side. **Positive is good for the pitcher.** `delta_run_exp` is the same number from the
batter's side, with the opposite sign. It was blank on the same 11 sample rows that lacked pitch
data.

The table below shows the average run value of each result in the 2026-09-01 sample, from the
pitcher's side. It shows which direction is good and how large the numbers are: a home run costs the
pitcher almost two runs, and an out gains about a quarter of a run. The saved daily files do not keep
`description`, `events` or `bb_type`, so these averages cannot be recalculated from `data/raw`.

| Result             | Average |   | Batted ball (balls hit into play) | Average |
|--------------------|---------|---|-----------------------------------|---------|
| home run           | -1.84   |   | line drive                        | -0.29   |
| single             | -0.45   |   | fly ball                          | -0.16   |
| walk               | -0.24   |   | ground ball                       | +0.01   |
| ball               | -0.05   |   | popup                             | +0.23   |
| called strike      | +0.05   |   |                                   |         |
| strikeout          | +0.22   |   |                                   |         |
| field out          | +0.26   |   |                                   |         |

## Season coverage

An early check of whether older seasons have spin and movement measurements, done before full seasons
were downloaded. One June day with games was sampled from each season. The values are the share of
rows that have each measurement. 2015 and 2016 are not used and are not in `data/raw`, so their rows
cannot be checked again. Full-season numbers for the seasons used are under "Cleaning losses" below.

| Season | Rows that day | Spin rate | Movement | Run value |
|--------|---------------|-----------|----------|-----------|
| 2015   | 4,786         | 93%       | 100%     | 100%      |
| 2016   | 3,186         | 93%       | 100%     | 99%       |
| 2017   | 4,524         | 98%       | 99%      | 100%      |
| 2018   | 4,712         | 98%       | 99%      | 99%       |
| 2021   | 2,932         | 100%      | 100%     | 100%      |

- Spin rate is mostly complete from 2017, the first season used.
- 2020 had only 60 games and is left out.
- Whether measurements can be compared across changes to the tracking system has not been checked.

## Cleaning losses

How many pitches the cleaning step (`clean_pitches`) removes, and why. Removed pitches never reach
the model, so losing many of one kind of pitch would bias it. These counts compare the daily files
before and after cleaning, for full seasons. Every downloaded row is a regular-season pitch
(`hfGT=R`), and no season has duplicate pitches.

| Season | Downloaded | Kept    | Removed | Share  | Pitch type blank or removed | Missing a value |
|--------|------------|---------|---------|--------|-----------------------------|-----------------|
| 2017   | 724,627    | 703,156 | 21,471  | 2.96%  | 9,661                       | 11,810          |
| 2018   | 724,452    | 706,619 | 17,833  | 2.46%  | 7,589                       | 10,244          |
| 2019   | 735,090    | 714,731 | 20,359  | 2.77%  | 7,938                       | 12,421          |
| 2021   | 712,320    | 705,777 | 6,543   | 0.92%  | 3,922                       | 2,621           |
| 2022   | 710,210    | 704,346 | 5,864   | 0.83%  | 3,920                       | 1,944           |
| 2023   | 720,684    | 711,649 | 9,035   | 1.25%  | 4,996                       | 4,039           |
| 2024   | 711,899    | 703,465 | 8,434   | 1.18%  | 5,143                       | 3,291           |
| 2025   | 712,528    | 706,003 | 6,525   | 0.92%  | 4,667                       | 1,858           |
| 2026   | 716,792    | 710,761 | 6,031   | 0.84%  | 4,955                       | 1,076           |

In total, 6,366,507 pitches are kept. No pitch was removed for an impossible count or as a duplicate.

- The largest cause in every season is a blank pitch type (2,054 to 7,329 rows). The rest are the
  codes removed on purpose (`EP`, `FA`, `KN`, `PO`, `SC`, `UN`). Why Savant leaves the type blank on
  those rows has not been checked.
- Nearly all of "Missing a value" is spin rate, not speed, movement or run value. The exception
  worth noting is the 210 pitches in 2021 with no location or strike zone.

### Sliders without spin rate, 2017-2019

Before 2021, most pitches missing a spin rate are sliders:

| Season | Sliders | Missing spin | Share |
|--------|---------|--------------|-------|
| 2017   | 109,351 | 8,701        | 8.0%  |
| 2018   | 112,772 | 8,053        | 7.1%  |
| 2019   | 119,233 | 9,332        | 7.8%  |
| 2021   | 118,000 | 394          | 0.3%  |

What the data shows:

- It is not caused by a few bad games. Only one game in 2019 was missing spin on all of its sliders,
  so the losses are spread inside games.
- Some pitchers lose far more than others. Among pitchers with 30 or more sliders, the middle pitcher
  loses 3.3% to 4.6% of them, and one pitcher in ten loses more than about 22.5% to 24.7%. In each
  season, 27 to 45 pitchers lose more than a quarter of their sliders. None lose more than half.
- The 30-pitch cutoff is barely affected. In each season, 6 to 9 pitchers drop below 30 sliders (for
  example, the number with at least 30 goes from 446 to 437 in 2017).
- The lost sliders differ from the kept ones. They are 0.3 to 0.7 mph slower and have about 1.0 to
  1.6 inches less vertical movement. Their run value per pitch is nearly the same (within 0.006).
  This compares all lost sliders with all kept sliders, not sliders from the same pitcher, so part of
  the difference may come from different pitchers. That has not been separated.

What this means: in 2017-2019, the model only sees the sliders that have a spin rate, which are
slightly faster and move more vertically than the lost ones. Run value is nearly unaffected. The
cause of the missing spin has not been found. From 2021 on, sliders are not affected this way. Other
pitch types lose a smaller share in 2017-2019 (in 2017, about 2% of curveballs and about 5% of
splitters). Only 2017 was checked by pitch type.

These rows are left as they are.

## Cutoffs

Counted in regular-season pitches, because the pitch data has no innings column.

- **Training the model:** every cleaned pitch from every pitcher, including relievers. No cutoff.
- **Pitch-type scores (not built yet): at least 30 pitches** of that type in a season, for the pitch
  lines on each pitcher's page and the list of best pitches. With fewer pitches, the average is
  mostly luck. This number is a judgment call.
- **Rankings: at least 1,850 pitches** in the season (about 115 innings). This keeps relievers out of
  the starter rankings.

## Starters (ranking cutoff)

Rankings cover only starters. The pitch data has no innings or games-started column, so starters and
relievers have to be separated by pitch count alone. The tables below check where 1,850 pitches
falls.

The counts come from season totals in MLB's Stats API, which include pitches thrown
(`numberOfPitches`), games started (`gamesStarted`), games played (`gamesPlayed`) and outs (`outs`)
for each pitcher, for 2017-2019 and 2021-2026:

```
https://statsapi.mlb.com/api/v1/stats?stats=season&group=pitching&season=2025
  &gameType=R&playerPool=ALL&sportIds=1&limit=3000
```

Most pitches thrown in one season, 2017-2026 (without 2020):

| Group                                | Most pitches |
|--------------------------------------|--------------|
| Never started a game                 | 1,640 (2026) |
| At most 3 to 5 starts                | 1,821 (2019) |
| At most 8 starts                     | 2,398 (2018) |

Pitchers with 6 to 8 starts and at least 140 innings work like starters. A cutoff high enough to
remove them (about 2,400) would also remove more than half of all pitchers with 10 or more starts.

Pitchers who reach 1,850 pitches. "All pitches" counts MLB's season totals. "Ranked" counts the
cleaned pitches, which is what the rankings use, so it can be slightly lower.

| Season | All pitches | Ranked |
|--------|-------------|--------|
| 2017   | 123         | 120    |
| 2018   | 126         | 126    |
| 2019   | 118         | 115    |
| 2021   | 108         | 106    |
| 2022   | 115         | 114    |
| 2023   | 113         | 111    |
| 2024   | 113         | 112    |
| 2025   | 113         | 113    |
| 2026   | 121         | 121    |

## Sources for double-checking

These are not model inputs. They can be used to check the numbers calculated for each pitcher.

Savant's pitch movement leaderboard (columns `pitcher_id`, `pitch_type`, `avg_speed`,
`pitches_thrown`):

```
https://baseballsavant.mlb.com/leaderboard/pitch-movement
  ?year=2026&team=&min=q&pitch_type=FF&hand=&csv=true
```

Savant's pitch arsenal leaderboard (columns `player_id`, `pitch_type`, `pitches`,
`run_value_per_100`, `run_value`, `whiff_percent`):

```
https://baseballsavant.mlb.com/leaderboard/pitch-arsenal-stats
  ?type=pitcher&pitchType=&year=2026&team=&min=100&csv=true
```

It has one row per pitcher, season and pitch type, the same shape as the planned pitch-type scores,
so it will be the main check for them. Before relying on it, check that its signs match totals of
`delta_pitcher_run_exp`, which has not been done yet. Its pitch counts are well below season totals,
so it cannot be used to count pitchers who reach a cutoff.

## Storage

- **Raw downloads:** one Parquet file per day in `data/raw/`, named `savant_YYYY-MM-DD.parquet`. Days
  with no games are saved as empty files so they are not requested again. Not saved to Git.
- **Database:** `data/pitches.db`, a SQLite database. Not saved to Git.

### `pitches`

One row per cleaned pitch, added by `insert_pitches` in `db.py`. A pitch is identified by
`(game_pk, at_bat_number, pitch_number)`, so loading the same pitch twice stores it once. The number
of rows in each season is the "Kept" column under "Cleaning losses".

| Column          | Type    | From Savant column      | Notes                                         |
|-----------------|---------|-------------------------|-----------------------------------------------|
| `game_pk`       | INTEGER | `game_pk`               | Game id                                       |
| `at_bat_number` | INTEGER | `at_bat_number`         | Which at-bat in the game                      |
| `pitch_number`  | INTEGER | `pitch_number`          | Which pitch in the at-bat                     |
| `pitcher_id`    | INTEGER | `pitcher`               | MLB player id                                 |
| `player_name`   | TEXT    | `player_name`           | "Last, First"                                 |
| `p_throws`      | TEXT    | `p_throws`              | `L` or `R`                                    |
| `pitch_type`    | TEXT    | `pitch_type`            | After `CS` is renamed to `CU`                 |
| `velo_mph`      | REAL    | `release_speed`         | mph                                           |
| `spin_rpm`      | REAL    | `release_spin_rate`     | rpm                                           |
| `hb_in`         | REAL    | `pfx_x`                 | Inches (feet x 12). Not yet flipped for the pitcher's hand |
| `ivb_in`        | REAL    | `pfx_z`                 | Inches (feet x 12)                            |
| `run_value`     | REAL    | `delta_pitcher_run_exp` | Positive is good for the pitcher              |
| `season`        | INTEGER | year of `game_date`     |                                               |
| `stand`         | TEXT    | `stand`                 | Batter's side, `L` or `R`                     |
| `balls`         | INTEGER | `balls`                 | 0-3, before the pitch                         |
| `strikes`       | INTEGER | `strikes`               | 0-2, before the pitch                         |
| `plate_x_in`    | REAL    | `plate_x`               | Inches (feet x 12). Not yet flipped for the batter's side |
| `plate_z_in`    | REAL    | `plate_z`               | Inches (feet x 12)                            |
| `sz_top_in`     | REAL    | `sz_top`                | Inches (feet x 12)                            |
| `sz_bot_in`     | REAL    | `sz_bot`                | Inches (feet x 12)                            |

`game_date` and `game_type` are removed after cleaning. Every row is a regular-season pitch, and the
date is only needed to find the season.

### `pitcher_scores`

One row per pitcher and season, rebuilt each time `pitchlab.train` runs.

| Column | Meaning |
|---|---|
| `pitcher_id`, `season` | Which pitcher and season the row is for |
| `player_name`, `p_throws` | Name and throwing hand |
| `pitches` | Pitches thrown |
| `pitching_runs`, `pitching_per100` | Total score and rate score |
| `actual_runs`, `actual_per100` | Actual run value, in total and per 100 pitches |
| `gap` | `actual_runs` minus `pitching_runs` |
| `n_pitch_types` | Pitch types thrown at least 30 times |
| `is_starter` | Whether the pitcher reached 1,850 pitches |
| `rank`, `percentile` | Position among that season's starters. Empty for everyone else |
