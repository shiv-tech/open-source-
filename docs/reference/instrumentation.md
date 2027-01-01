# Instrumentation and signal calculations

## Calibration

Use a single consistent physical unit at each boundary. The column called raw always holds the event before pipeline calibration. The register adapter also stores the original integer in metadata if its ingress scale is non-identity.

| Operation | Definition | Worked example |
| --- | --- | --- |
| Two-point linear calibration | y = L + (x − a)(H − L)/(b − a) | [4,20] mA to [0,100] kPa gives 50 kPa at 12 mA |
| Voltage scaling | y = L + V(H − L)/10 | [0,10] V to [−50,150] °C gives 0 °C at 2.5 V |
| Zero and span | y = y₀ + (x − measured zero) × reference span / measured span | Zero 2, measured span 100, reference span 200, x = 52 gives 100 |
| Signed measurement error | measured − reference | 49 − 50 = −1 |
| Absolute percentage error | 100 × abs(error/reference) | A reading of 49 against 50 gives 2%. A zero reference is undefined |
| Sensitivity | Δoutput/Δinput | 16 mA over 100 kPa gives 0.16 mA/kPa |
| Endpoint-inclusive resolution | (high − low)/(2^bits − 1) | 0–10 V over 4096 codes gives about 2.442 mV per adjacent code |

Reject non-finite inputs, reversed or empty input spans and values beyond the calibrated interval. Reverse output spans are permitted. Use `linear(..., extrapolate=True)` only for deliberate extrapolation. Nominal ADC bin width may instead use 2^bits, depending on converter specification. The calculation above uses endpoint codes. Uncertainty budgets and traceable calibration require separate metrology procedures.

Unit conversion maps through a canonical dimension. If canonical = a × x + b, the result in another unit is (canonical − b₂)/a₂. Thus 32 °F maps to 0 °C and 273.15 K. Reject incompatible dimensions. The supported table is in `calibration/units.py`.

### Correct a thermometer with two reference baths

In this synthetic example, the thermometer reads 1 °C high in an ice bath and 1 °C low in a warm bath. A constant offset would fix one endpoint and make the other worse.

| Bath | Indicated temperature (input) | Reference temperature (output) |
| --- | ---: | ---: |
| Ice | 1 °C | 0 °C |
| Warm | 49 °C | 50 °C |

The indicated span is 49 − 1 = 48 °C. The reference span is 50 − 0 = 50 °C. For a reading of *x* in degrees Celsius, subtract the lower indication and scale by the ratio of spans. The corrected temperature in degrees Celsius is **0 + (x − 1) × 50 / 48**. At 25 °C the reading is halfway between the indications, so the correction leaves it unchanged.

```python
from sensorflow.calibration import linear

for reading in (1, 25, 49):
    print(linear(reading, raw_low=1, raw_high=49, low=0, high=50))
# 0.0
# 25.0
# 50.0
```

An indication of 0.9 °C is within the reference range but below the lowest measured input. By default, `linear(0.9, 1, 49, 0, 50)` raises `ValueError` instead of extrapolating.

## Filtering and statistics

- The moving average of the last w samples is their sum divided by their count. Startup windows are partial. The streaming implementation updates Welford's mean and second central moment as items enter and leave a bounded deque. A request for a window larger than the entire supplied signal is rejected. For `[0, 1, 2, 3]` with w = 3, the means are `[0, 0.5, 1, 2]` in the input unit. This causal filter has a group delay of (w − 1)/2 samples once full. `moving_average` returns aligned means without allocating a list of variance snapshots. Use `rolling` when you need counts and variances as well.
- The exponential moving average is y[i] = αx[i] + (1 − α)y[i−1] with y[0] = x[0]. For α = 0.5 and [0, 1, 1] the result is [0, 0.5, 0.75].
- The first-order low-pass filter uses α = 2πf_c / (f_s + 2πf_c). The complementary high-pass residual is x − y. Require 0 < f_c < f_s/2. A filter cannot remove aliasing already introduced by a low sampling rate.
- The offline median filter takes the center of an odd window with truncated edges. The streaming configuration uses only present and past values. A five-point trace [0, 0, 100, 0, 0] becomes all zeros using a centered three-sample median.
- The scalar Kalman filter models a random walk. Predict P′ = P + Q, compute K = P′/(P′ + R), then update x̂ ← x̂ + K(z − x̂) and P ← (1 − K)P′. The first sample initializes the estimate. Tune Q and R against independent validation data.
- The optional Butterworth routine designs second-order sections and performs forward/backward zero-phase filtering. It needs more than 3(order + 1) samples. Its effective magnitude is squared. It uses future samples, so it is for historical analysis only.
- RMS is sqrt(mean(x²)). Scaling by the maximum magnitude first reduces overflow risk. Variance is the mean squared deviation from the mean. Choose sample variance for an n − 1 denominator. Standard deviation is its square root. Rate of change is successive difference divided by the positive sampling interval.
- Min-max normalization is (x − min)/(max − min). A constant series maps to zeros. Polyphase resampling uses an anti-alias filter and a rational target/source rate. Peak detection accepts a minimum height and separation in samples.

## Frequency spectrum

Uniform sampling at f_s Hz for N samples gives bins k f_s / N. For real input, amplitude is 2 abs(X[k])/N except DC and the even-length Nyquist bin, each divided by N once. A two-unit sine wave with exactly five cycles in one second and 64 samples peaks at 5 Hz and amplitude 2. A noninteger number of cycles causes spectral leakage. The API removes the mean and uses a rectangular window. It reads the most recent contiguous run of good raw samples and stops at missing data or intervals that differ from nominal by more than 5%. The number excluded is returned. The dashboard cannot infer true mechanical vibration frequencies from a one-sample-per-second demo.

NumPy supplies the FFT. The lightweight fallback evaluates the DFT directly for at most 2,048 points. For large workloads use the scientific extra. The [SciPy signal reference](https://docs.scipy.org/doc/scipy/reference/signal.html) specifies filter and resampling conventions. Run `uv run --extra science pytest tests/unit/test_instrumentation.py tests/property/test_stream.py` for known-tone, rejection, interpolation, rolling-window and range checks.
