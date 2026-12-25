"""Fixed, reproducible structure-only baseline and grouped validation."""
import math
from collections import defaultdict

import numpy as np
from rdkit import Chem, DataStructs
from rdkit.Chem import Descriptors, rdFingerprintGenerator, rdMolDescriptors
from scipy.stats import spearmanr
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
from sklearn.kernel_ridge import KernelRidge
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from sklearn.model_selection import GroupKFold
from .common import need

FINGERPRINT = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048, includeChirality=True)
DESCRIPTORS = (
    Descriptors.MolWt, Descriptors.MolLogP, rdMolDescriptors.CalcTPSA,
    rdMolDescriptors.CalcNumHBA, rdMolDescriptors.CalcNumHBD,
    rdMolDescriptors.CalcNumRotatableBonds, rdMolDescriptors.CalcNumAromaticRings,
    rdMolDescriptors.CalcFractionCSP3,
)


ALGORITHMS = ("ridge", "tanimoto_krr", "random_forest", "extra_trees")
PARAMETERS = {
    "ridge": dict(alpha=10.0, descriptor_scaling="training_fold_standardization"),
    "tanimoto_krr": dict(alpha=0.1, fingerprint_weight=0.8, descriptor_weight=0.2,
                         descriptor_rbf_gamma=1/8, descriptor_scaling="training_fold_standardization"),
    "random_forest": dict(n_estimators=384, min_samples_leaf=2, max_features=0.7,
                          random_state=12020, bootstrap=True),
    "extra_trees": dict(n_estimators=384, min_samples_leaf=2, max_features=0.7,
                        random_state=12020, bootstrap=False),
}


class TanimotoKernelRidge:
    """Apply a weighted Tanimoto/RBF kernel to the same fingerprints and descriptors."""
    def __init__(self):
        self.scaler = StandardScaler()
        self.regressor = KernelRidge(alpha=PARAMETERS["tanimoto_krr"]["alpha"], kernel="precomputed")

    def kernel(self, x):
        fp = x[:, :2048]
        dot = fp @ self.training_fp.T
        union = np.sum(fp, axis=1)[:, None] + self.training_fp.sum(axis=1)[None, :] - dot
        tanimoto = np.divide(dot, union, out=np.zeros_like(dot), where=union != 0)
        descriptors = self.scaler.transform(x[:, 2048:])
        squared = np.sum((descriptors[:, None, :] - self.training_desc[None, :, :])**2, axis=2)
        params = PARAMETERS["tanimoto_krr"]
        rbf = np.exp(-params["descriptor_rbf_gamma"] * squared)
        return params["fingerprint_weight"] * tanimoto + params["descriptor_weight"] * rbf

    def fit(self, x, y):
        self.training_fp = x[:, :2048].copy()
        self.training_desc = self.scaler.fit_transform(x[:, 2048:])
        self.regressor.fit(self.kernel(x), y)
        return self

    def predict(self, x):
        return self.regressor.predict(self.kernel(x))


def estimator(algorithm, workers):
    if algorithm == "ridge":
        prep = ColumnTransformer([("descriptors", StandardScaler(), slice(2048, None))],
                                 remainder="passthrough")
        return make_pipeline(prep, Ridge(alpha=PARAMETERS[algorithm]["alpha"]))
    if algorithm == "tanimoto_krr":
        return TanimotoKernelRidge()
    ensembles = {"random_forest": RandomForestRegressor, "extra_trees": ExtraTreesRegressor}
    return ensembles[algorithm](**PARAMETERS[algorithm], n_jobs=workers)


def ranking_metrics(real, pred):
    size = max(1, math.ceil(len(real) * 0.2))
    chosen = set(np.argsort(pred, kind="stable")[:size])
    lowest = set(np.argsort(real, kind="stable")[:size])
    rho = spearmanr(real, pred).statistic if len(real) > 1 and np.ptp(real) and np.ptp(pred) else None
    return dict(top20_percent_size=size, top20_percent_hits=len(chosen & lowest),
                top20_percent_recall=len(chosen & lowest) / size,
                spearman=float(rho) if rho is not None and math.isfinite(rho) else None)


def metrics(real, pred):
    error = pred - real
    return dict(n=len(real), mae_ev=float(np.mean(np.abs(error))),
                rmse_ev=float(np.sqrt(np.mean(error**2))),
                r2=(float(1 - np.sum(error**2) / np.sum((real - np.mean(real))**2))
                    if len(real) > 1 and np.std(real) > 0 else None))


def matrix(rows):
    vectors, fps = [], []
    for row in rows:
        mol = Chem.MolFromSmiles(row["product_smiles"])
        need(mol is not None, f"Invalid product {row['id']}")
        fp = FINGERPRINT.GetFingerprint(mol)
        fps.append(fp)
        vectors.append(np.r_[np.asarray(fp, dtype=np.float32), [fn(mol) for fn in DESCRIPTORS]])
    return np.asarray(vectors, dtype=np.float32), fps


def diverse_extend(rows, count, seed_rows=()):
    """Deterministically choose ``count`` rows by farthest-first diversity seeded by existing rows."""
    need(count >= 0, "count must be non-negative")
    rows = sorted(rows, key=lambda r: r["id"])
    seed_rows = sorted(seed_rows, key=lambda r: r["id"])
    need(len(rows) >= count, f"Insufficient candidates: {len(rows)} < requested {count}")
    if count == 0:
        return []
    combined = seed_rows + rows
    _, fps = matrix(combined)
    offset = len(seed_rows)
    distance = np.ones(len(combined))
    blocked = set()
    for index in range(offset):
        similarity = DataStructs.BulkTanimotoSimilarity(fps[index], fps)
        distance = np.minimum(distance, 1 - np.asarray(similarity))
        blocked.add(index)
    distance[list(blocked)] = -1
    chosen = []
    available = np.arange(offset, len(combined))
    while len(chosen) < count:
        index = int(available[int(np.argmax(distance[available]))])
        chosen.append(index)
        similarity = DataStructs.BulkTanimotoSimilarity(fps[index], fps)
        distance = np.minimum(distance, 1 - np.asarray(similarity))
        distance[list(blocked) + chosen] = -1
    return [rows[index - offset]["id"] for index in chosen]


def diverse_initial(rows, size, seed_ids=()):
    """Deterministic farthest-first sampling on full product fingerprints."""
    need(len(rows) >= size, f"Insufficient candidates: {len(rows)} < initial_samples={size}")
    seeds = list(dict.fromkeys(seed_ids))
    need(len(seeds) <= size, "seed_ids exceed requested size")
    by_id = {row["id"]: row for row in rows}
    need(all(identifier in by_id for identifier in seeds), "Unknown seed_ids")
    seed_rows = [by_id[identifier] for identifier in seeds]
    remaining = [row for row in rows if row["id"] not in set(seeds)]
    return seeds + diverse_extend(remaining, size - len(seeds), seed_rows=seed_rows)


def train_predict(rows, labels, algorithm, workers=1):
    """Labels must already be restricted to this branch's baseline and acquisitions."""
    need(algorithm in ALGORITHMS, "Unsupported algorithm")
    x, _ = matrix(rows)
    train = np.asarray([i for i, r in enumerate(rows) if r["id"] in labels], dtype=int)
    need(len(train) >= 10, "insufficient_training_data: at least 10 accepted labels required")
    y = np.asarray([labels[rows[i]["id"]]["gap_ev"] for i in train], dtype=float)
    need(np.isfinite(y).all(), "Nonfinite labels")
    groups = np.asarray([r["cv_group"] for r in rows])
    n_groups = len(set(groups[train]))
    need(n_groups >= 2, "insufficient_training_groups: need >=2 independent scaffold groups")
    oof = np.empty(len(y))
    folds = []
    with threadpool_limits(limits=workers):
        for number, (a, b) in enumerate(GroupKFold(n_splits=min(5, n_groups)).split(x[train], y, groups[train]), 1):
            model = estimator(algorithm, workers).fit(x[train[a]], y[a])
            oof[b] = model.predict(x[train[b]])
            folds.append({"fold": number, **metrics(y[b], oof[b]), **ranking_metrics(y[b], oof[b])})
        model = estimator(algorithm, workers).fit(x[train], y)
        pool = [i for i, r in enumerate(rows) if r["id"] not in labels]
        predictions = model.predict(x[pool]) if pool else []
    ranked = sorted([{"id": rows[i]["id"], "predicted_gap_ev": float(value)} for i, value in zip(pool, predictions)],
                    key=lambda r: (r["predicted_gap_ev"], r["id"]))
    return ranked, {"algorithm": algorithm, "parameters": PARAMETERS[algorithm], "training_ids": [rows[i]["id"] for i in train],
                    "group_count": n_groups, "metrics": metrics(y, oof), "fold_metrics": folds}


