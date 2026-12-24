"""Advisory model experiments, never control actions."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from sensorflow.analytics.detectors import trend
from sensorflow.api.context import Current
from sensorflow.api.routes import Limit, Offset
from sensorflow.domain import Contract, Identifier, Quality
from sensorflow.ml import Experiment, Inference, ModelVersion, Prediction
from sensorflow.ml.experiment import predict, registry, train

router = APIRouter(prefix="/api/v1")


@router.post("/models/train", status_code=201)
def train_model(spec: Experiment, ctx: Current) -> ModelVersion:
    return train(ctx.runtime.db, ctx.org, spec)


@router.get("/models")
def versions(ctx: Current, limit: Limit = 100, offset: Offset = 0) -> list[ModelVersion]:
    return registry(ctx.runtime.db, ctx.org, limit, offset)


@router.post("/models/{model_id}/predict")
def inference(model_id: Identifier, body: Inference, ctx: Current) -> Prediction:
    try:
        return predict(ctx.runtime.db, ctx.org, model_id, body)
    except LookupError as exc:
        raise HTTPException(404, "Model not found") from exc


class Projection(Contract):
    sensor_id: str
    unit: str
    latest: float
    slope_per_second: float
    upper_limit: float
    seconds_to_limit: float | None
    observations: int
    simulated: bool
    advisory: bool = True


@router.get("/maintenance/{sensor_id}")
def projection(
    sensor_id: Identifier,
    ctx: Current,
    upper_limit: Annotated[float, Query(allow_inf_nan=False)],
    window: Annotated[int, Query(ge=8, le=512)] = 30,
) -> Projection:
    """Least-squares slope extrapolation to an upper bound. No lifetime guarantee."""
    sensor = next((s for s in ctx.runtime.db.list_sensors(ctx.org) if s.id == sensor_id), None)
    if not sensor:
        raise HTTPException(404, "Unknown sensor")
    rows = ctx.runtime.db.history(ctx.org, sensor_id=sensor_id, limit=window)
    values: list[float] = []
    previous = None
    for row in rows:
        raw = row.raw
        if raw.value is None or raw.quality != Quality.GOOD:
            break
        if (
            previous
            and abs((previous - raw.timestamp).total_seconds() - sensor.interval)
            > 0.05 * sensor.interval
        ):
            break
        values.append(raw.value)
        previous = raw.timestamp
    if len(values) < 8:
        raise HTTPException(422, "At least eight consecutive good readings are required")
    slope = trend(values[::-1]) / sensor.interval
    seconds = (
        0.0
        if values[0] >= upper_limit
        else (upper_limit - values[0]) / slope
        if slope > 0
        else None
    )
    return Projection(
        sensor_id=sensor_id,
        unit=sensor.unit,
        latest=values[0],
        slope_per_second=slope,
        upper_limit=upper_limit,
        seconds_to_limit=seconds,
        observations=len(values),
        simulated=any(r.raw.source_protocol == "simulator" for r in rows),
    )
