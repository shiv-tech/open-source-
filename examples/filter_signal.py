"""Compare smoothing and noise reduction on a known spike."""

from sensorflow.processing.signal import median_filter, moving_average

raw = [10, 10, 32, 10, 10]
print(median_filter(raw, 3))
print(moving_average(raw, 3))
