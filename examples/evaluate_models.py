"""Evaluate the specified synthetic fixture. No deployment or real-world inference."""

import json

from sensorflow.ml import Experiment
from sensorflow.ml.experiment import dependencies, fit, synthetic


def main() -> None:
    print("SYNTHETIC ONLY", dependencies())
    for algorithm in (
        "isolation_forest",
        "local_outlier_factor",
        "linear_regression",
        "random_forest",
        "persistence",
    ):
        spec = Experiment(sensor_id="bench", algorithm=algorithm, samples=600, seed=42)
        values, truth = synthetic(spec)
        model = fit(spec, tuple(values), tuple(truth))
        print(
            json.dumps(
                {
                    "algorithm": algorithm,
                    "split": model.split,
                    "test_positive": sum(truth[-model.split[-1] :]),
                    "metrics": model.metrics,
                }
            )
        )


if __name__ == "__main__":
    main()
