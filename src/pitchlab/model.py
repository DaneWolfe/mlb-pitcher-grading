"""A small PyTorch pitch model and the type-and-count baseline it must beat."""

import pandas as pd
import numpy as np
import torch
import copy
import logging
import time
import pickle
from torch import nn
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

BATCH_SIZE = 1024
MAX_EPOCHS = 300
PATIENCE = 10
# An epoch only counts as progress if it beats the best validation loss by at least this much. Without it,
# tiny gains keep resetting the patience counter and training crawls on long after it has flattened out
MIN_DELTA = 1e-5
LEARNING_RATE = 1e-3
# Models that differ only in seed rank pitchers noticeably differently; averaging several steadies the ranking
ENSEMBLE_SIZE = 5

@dataclass(frozen = True)
class Columns:
    """The category columns, number columns, label, and optional weight that a model reads."""

    categories: list[str]
    numbers: list[str]
    label: str
    weight: str | None

PITCH = Columns(
    categories = ["pitch_type", "p_throws", "stand", "count"],
    numbers = ["velo_mph", "spin_rpm", "ivb_in", "hb_arm_in", "plate_x_away_in", "zone_height"],
    label = "run_value",
    weight = None
)

SEASON_AVG = Columns(
    categories = ["pitch_type", "p_throws"],
    numbers = ["velo_mph", "spin_rpm", "ivb_in", "hb_arm_in"],
    label = "run_value_per100",
    weight = "pitches"
)

class PitchNet(nn.Module):
    """A small neural network that turns each category column into a learned vector, joins those with the numbers, and passes them through two hidden layers."""

    def __init__(self, n_values: list[int], n_numbers: int, hidden: int = 32) -> None:
        super().__init__()
        # One lookup table of trainable numbers per category column, min(4, values) wide. It has to be a
        # ModuleList because tables in a plain list would never be trained
        self.embeddings = nn.ModuleList([nn.Embedding(n, min(4, n)) for n in n_values])
        width = sum(min(4, n) for n in n_values) + n_numbers
        self.layers = nn.Sequential(
            # The first layer's input size must equal the width of the glued row, which is every embedding plus the numbers
            nn.Linear(width, hidden),
            nn.ReLU(),
            nn.Linear(hidden, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 1)
        )

    def forward(self, category_idx: list[torch.Tensor], numbers: torch.Tensor) -> torch.Tensor:
        """Predict a value for each row of a batch."""

        vectors = [embedding(idx) for embedding, idx in zip(self.embeddings, category_idx)]
        x = torch.cat(vectors + [numbers], dim = 1)
        # The last layer gives shape (batch, 1); squeeze(1) flattens it to (batch,) to match the labels
        return self.layers(x).squeeze(1)

@dataclass
class Model:
    """A trained network plus the columns, maps, means, stds, and seed that predict() needs."""

    net: PitchNet
    columns: Columns
    category_maps: dict[str, dict[str, int]]
    means: pd.Series
    stds: pd.Series
    seed: int

def _category_codes(column: pd.Series, mapping: dict[str, int]) -> torch.Tensor:
    """Turn a text column into integer codes using mapping. Internal helper for encode."""

    codes = column.astype(str).map(mapping)
    # A value missing from the mapping becomes NaN, which would turn into a garbage integer below
    unseen = int(codes.isna().sum())

    if unseen > 0:
        raise ValueError(f"{unseen} rows in {column.name} have a value not seen in training")

    return torch.tensor(codes.to_numpy(), dtype = torch.long)

def encode(rows: pd.DataFrame, columns: Columns, category_maps: dict[str, dict[str, int]], means: pd.Series, stds: pd.Series) -> tuple[list[torch.Tensor], torch.Tensor]:
    """Turn rows into one code tensor per category column plus the standardized numbers. The means and stds must come from the training rows."""

    category_idx = [_category_codes(rows[c], category_maps[c]) for c in columns.categories]
    numbers = torch.tensor(((rows[columns.numbers] - means) / stds).to_numpy(), dtype = torch.float32)

    return category_idx, numbers

def baseline_average(train: pd.DataFrame, rows: pd.DataFrame, by: list[str], columns: Columns = PITCH) -> pd.Series:
    """Predict each row's label as the weighted average label of its group in train, where a group is one combination of the by columns."""

    weight = _weights(train, columns).numpy()

    groups = train[by].astype(str).assign(total = train[columns.label].to_numpy() * weight, weight = weight)
    sums = groups.groupby(by, as_index = False)[["total", "weight"]].sum()
    sums["average"] = sums["total"] / sums["weight"]

    # A left merge keeps rows in their order; a combination missing from train gets NaN
    looked_up = rows[by].astype(str).merge(sums[by + ["average"]], on = by, how = "left")

    return pd.Series(looked_up["average"].to_numpy(), index = rows.index)

def predict(model: Model, rows: pd.DataFrame) -> pd.Series:
    """Return the model's predicted value for each of rows, in the units of its label, as a Series with the same index."""

    inputs = encode(rows, model.columns, model.category_maps, model.means, model.stds)
    model.net.eval()

    # no_grad skips the bookkeeping PyTorch keeps for training; predicting doesn't need it
    with torch.no_grad():
        out = model.net(*inputs)

    return pd.Series(out.numpy(), index = rows.index)

def new_seed() -> int:
    """Draw a fresh random seed (32-bit). Log it and store it with the results so the run can be repeated."""

    # SeedSequence().entropy is 128 bits, too big for torch.manual_seed, so it is cut down to 32 bits
    return int(np.random.SeedSequence().entropy % 2 ** 32)

def split_validation(train: pd.DataFrame, seed: int, fraction: float = 0.1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Randomly set aside about the given fraction of train for validation. Returns fit_rows and validation_rows."""

    # One random number per row, and rows below fraction become validation. The same seed gives the same split
    is_validation = np.random.default_rng(seed).random(len(train)) < fraction

    return train[~is_validation], train[is_validation]

def split_by_season(df: pd.DataFrame, test_seasons: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Send rows from test_seasons to the test set and every other season to training. Returns train and test."""

    is_test = df["season"].isin(test_seasons)

    return df[~is_test], df[is_test]

def weighted_rmse(pred: pd.Series, rows: pd.DataFrame, columns: Columns) -> float:
    """The square root of the weighted mean squared error, in the units of the label. Lower is better."""

    weight = _weights(rows, columns).numpy()

    error = (pred.to_numpy() - rows[columns.label].to_numpy()) ** 2

    return float(np.sqrt((weight * error).sum() / weight.sum()))

def _weighted_mse(pred: torch.Tensor, target: torch.Tensor, weight: torch.Tensor) -> torch.Tensor:
    """Mean squared error where each row counts in proportion to its weight."""

    return (weight * (pred - target) ** 2).sum() / weight.sum()

def _weights(rows: pd.DataFrame, columns: Columns) -> torch.Tensor:
    """Each row's weight, which is the weight column if there is one and 1 for every row otherwise."""

    if columns.weight is None:
        return torch.ones(len(rows))

    return torch.tensor(rows[columns.weight].to_numpy(), dtype = torch.float32)

def fit(train: pd.DataFrame, columns: Columns = PITCH, kind: str = "mlp", seed: int | None = None) -> Model:
    """Train a network on train and return it with everything predict needs. A random tenth of train is set aside to stop training once it stops improving. If seed is None, a fresh one is drawn."""

    if kind != "mlp":
        raise NotImplementedError("Only choice available is mlp")

    if seed is None:
        seed = new_seed()
    logger.info("Training with seed %d", seed)

    torch.manual_seed(seed)

    category_maps = {
        c: {v: i for i, v in enumerate(sorted(train[c].astype(str).unique()))}
        for c in columns.categories
    }

    means = train[columns.numbers].mean()
    stds = train[columns.numbers].std()

    fit_rows, val_rows = split_validation(train, seed)

    fit_in = encode(fit_rows, columns, category_maps, means, stds)
    val_in = encode(val_rows, columns, category_maps, means, stds)

    fit_y = torch.tensor(fit_rows[columns.label].to_numpy(), dtype = torch.float32)
    fit_w = _weights(fit_rows, columns)

    val_y = torch.tensor(val_rows[columns.label].to_numpy(), dtype = torch.float32)
    val_w = _weights(val_rows, columns)

    net = PitchNet([len(category_maps[c]) for c in columns.categories], len(columns.numbers))
    optimizer = torch.optim.Adam(net.parameters(), lr = LEARNING_RATE)
    shuffler = torch.Generator().manual_seed(seed)

    best_loss = float("inf")
    best_state = copy.deepcopy(net.state_dict())
    stale_epochs = 0

    run_start = time.time()

    for epoch in range(MAX_EPOCHS):
        net.train()
        order = torch.randperm(len(fit_rows), generator = shuffler)

        for start in range(0, len(order), BATCH_SIZE):
            idx = order[start:start + BATCH_SIZE]
            pred = net([c[idx] for c in fit_in[0]], fit_in[1][idx])
            loss = _weighted_mse(pred, fit_y[idx], fit_w[idx])

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

        net.eval()
        with torch.no_grad():
            val_loss = _weighted_mse(net(*val_in), val_y, val_w).item()

        logger.info("Epoch %d, validation loss %.4f, best %.4f, %.0f s", epoch + 1, val_loss, min(best_loss, val_loss), time.time() - run_start)

        if val_loss < best_loss - MIN_DELTA:
            best_loss = val_loss
            best_state = copy.deepcopy(net.state_dict())
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= PATIENCE:
                break

    net.load_state_dict(best_state)
    logger.info("Stopped after %d epochs, best validation loss: %.4f", epoch + 1, best_loss)

    return Model(net, columns, category_maps, means, stds, seed)

def fit_ensemble(train: pd.DataFrame, folder: Path, columns: Columns = PITCH, size: int = ENSEMBLE_SIZE) -> list[Model]:
    """Return size models, loading the ones saved in folder and training the rest. Saved models are not checked against train, so delete the folder after changing the data or the training."""

    folder.mkdir(parents = True, exist_ok = True)
    models = []

    for i in range(1, size + 1):
        path = folder / f"model_{i}.pkl"

        if path.exists():
            with open(path, "rb") as f:
                model = pickle.load(f)
            if model.columns != columns:
                raise ValueError(f"{path} was trained with other columns. Delete it to retrain")
        else:
            model = fit(train, columns)
            # Written under another name first, so a stopped run can't leave a half-written file that counts as done
            partial = path.with_suffix(".tmp")
            with open(partial, "wb") as f:
                pickle.dump(model, f)

            partial.replace(path)
            logger.info("Saved %s", path)

        models.append(model)
    
    return models

def predict_ensemble(models: list[Model], rows: pd.DataFrame) -> pd.Series:
    """Return the average of the models' predictions for each of rows."""

    return sum(predict(model, rows) for model in models) / len(models)

def score_held_out(rows: pd.DataFrame, models_dir: Path) -> pd.DataFrame:
    """Return rows, grouped by season, with pred and baseline added, both built only from the other seasons."""

    scored = []

    for season in sorted(rows["season"].unique()):
        train, test = split_by_season(rows, [season])
        models = fit_ensemble(train, models_dir / f"held_out_{season}")

        by_type = baseline_average(train, test, ["pitch_type"])
        by_count = baseline_average(train, test, ["pitch_type", "count"]).fillna(by_type)

        scored.append(test.assign(pred = predict_ensemble(models, test), baseline = by_count))

    return pd.concat(scored)