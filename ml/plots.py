"""Charts saved as PNG (and logged to MLflow). Non-interactive backend: no window opens."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import roc_curve

COLORS = ["#2f5d8a", "#c8553d", "#6a994e", "#8d6a9f", "#e0a458"]


def _save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def roc_plot(curves: dict[str, tuple[np.ndarray, np.ndarray]], path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(5.5, 5))
    for (name, (y, p)), color in zip(curves.items(), COLORS, strict=False):
        fpr, tpr, _ = roc_curve(y, p)
        ax.plot(fpr, tpr, label=name, color=color)
    ax.plot([0, 1], [0, 1], ls="--", color="grey", lw=1)
    ax.set(xlabel="False positive rate", ylabel="True positive rate", title="ROC (test, out of time)")
    ax.legend(loc="lower right", fontsize=8)
    return _save(fig, path)


def calibration_plot(tables: dict[str, pd.DataFrame], path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(5.5, 5))
    hi = 0.0
    for (name, t), color in zip(tables.items(), COLORS, strict=False):
        ax.plot(t["mean_pd"], t["observed"], marker="o", label=name, color=color)
        hi = max(hi, t["mean_pd"].max(), t["observed"].max())
    ax.plot([0, hi], [0, hi], ls="--", color="grey", lw=1, label="perfect")
    ax.set(xlabel="Mean predicted PD (decile)", ylabel="Observed default rate", title="Calibration (test)")
    ax.legend(fontsize=8)
    return _save(fig, path)


def cost_plot(curve: pd.DataFrame, threshold: float, path: Path) -> Path:
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(curve["threshold"], curve["expected_cost"], color=COLORS[0])
    ax.axvline(threshold, ls="--", color=COLORS[1], label=f"chosen = {threshold:.3f}")
    ax.set(xlabel="PD threshold (reject if PD >= t)", ylabel="Expected cost per client", title="Cost matrix")
    ax.legend()
    return _save(fig, path)


def bar_plot(values: pd.Series, title: str, path: Path, xlabel: str = "") -> Path:
    v = values.sort_values()
    fig, ax = plt.subplots(figsize=(6.5, max(3, 0.28 * len(v) + 1)))
    ax.barh(v.index, v.to_numpy(), color=COLORS[0])
    ax.set(title=title, xlabel=xlabel)
    return _save(fig, path)


def confusion_plot(cm: np.ndarray, labels: list[str], path: Path, title: str) -> Path:
    norm = cm / cm.sum(axis=1, keepdims=True).clip(min=1)
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(labels)), labels, rotation=45, ha="right")
    ax.set_yticks(range(len(labels)), labels)
    for i in range(len(labels)):
        for j in range(len(labels)):
            if cm[i, j]:
                ax.text(
                    j,
                    i,
                    f"{norm[i, j]:.2f}",
                    ha="center",
                    va="center",
                    fontsize=7,
                    color="white" if norm[i, j] > 0.5 else "black",
                )
    ax.set(xlabel="Predicted", ylabel="True", title=title)
    return _save(fig, path)
