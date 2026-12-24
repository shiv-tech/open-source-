"""Versioned one-step forecasting and novelty detection for advisory experiments."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from sensorflow.domain import Contract, Identifier

type Algorithm = Literal[
    "isolation_forest", "local_outlier_factor", "linear_regression", "random_forest", "persistence"
]
NOVELTY = {"isolation_forest", "local_outlier_factor"}
LAGS = 8


class Experiment(Contract):
    sensor_id: Identifier
    algorithm: Algorithm
    source: Literal["synthetic", "history"] = "synthetic"
    seed: int = Field(default=42, ge=0, le=2**32 - 1)
    samples: int = Field(default=600, ge=100, le=5000)
    center: float = Field(default=25, ge=-1e10, le=1e10)
    spread: float = Field(default=1, ge=1e-6, le=1e9)
    confidence: float = Field(default=0.975, ge=0.8, le=0.9999)


class ModelVersion(Contract):
    id: str
    sensor_id: str
    algorithm: Algorithm
    created_at: datetime
    source: str
    synthetic: bool
    unit: str
    seed: int
    train_size: int
    calibration_size: int
    test_size: int
    features: list[str]
    threshold: float | None = None
    confidence: float
    versions: dict[str, str]
    metrics: dict[str, float]


class Inference(Contract):
    values: list[float] = Field(min_length=LAGS, max_length=2048)


class Prediction(Contract):
    version: str
    forecast: float | None = None
    anomaly: bool | None = None
    score: float | None = None
    drift: float
    explanation: str
    synthetic: bool
    advisory: Literal[True] = True
