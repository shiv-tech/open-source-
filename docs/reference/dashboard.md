# Monitoring workspace

Install the dashboard with `make dashboard` from a checkout using Node.js 22.12 or a compatible maintained Node release. Restart the API after building. A wheel built with these assets includes the full interface. A raw Python checkout without a dashboard build offers a small live monitor for the anonymous loopback demo.

Run `uv run sensorflow demo` and open [the local workspace](http://127.0.0.1:8765). The **Simulated** label identifies an all-virtual workspace. In a mixed workspace check individual registry labels and measurement sources. The Live indicator reports WebSocket connectivity. An online connection cannot prove a sensor is healthy. Check quality, timestamps and location before interpreting values.

The bundled dashboard loads fonts from the API's own origin. When serving the static build separately, keep the complete `assets/` directory beside `index.html` so labels render offline.

![Overview with synthetic motor readings](../assets/overview.png)

Choose **Switch to light theme** in the header for a higher-brightness workspace. The browser retains this choice between sessions. [Compare the light theme on the same virtual bench](../assets/overview-light.png).

## Views and actions

| View | Try this |
| --- | --- |
| Overview | Choose up to two of the four signal cards in the chart legend. Use 15 s, 30 s or one minute. Select a card to inspect the sensor. |
| Devices | Search by ID, name or location. Register a device and open it to list its sensors. |
| Sensor explorer | Search by name, sensor or device ID. Register a sensor on an existing device with a stable type, unit and sampling interval. |
| Live monitoring | Compare any two streams. Freeze just the display, or resume. Ctrl + scroll zooms and dragging pans. The two axes use independent scales. |
| Alert center | Create a mock rule, review its episode, acknowledge it and resolve it. Disabling a rule closes its open episode. |
| History | Query an inclusive UTC start and exclusive end. Review event quality, grouped statistics and a heatmap of good samples. Shorten the interval if the first 10,000 rows fill the query cap. |
| Signal processing | Compare raw and filtered readings, then inspect the raw FFT. Gaps can leave too few contiguous samples. Wait or choose another source. |
| Anomalies | Read the detector explanation and revision for the latest 100 flags. Detector-specific scores cannot be compared as probabilities. |
| Maintenance | Supply an engineering limit for a trend estimate. The optional ML extra adds versioned training, evaluation, one-step estimates and drift calculations. |
| Pipelines | Calibrate, convert, handle gaps, smooth and choose a detector. Save a new revision for future events. Recheck thresholds after changing units. |
| Simulator | Choose and start a seeded scenario. Pause, resume, stop or reset only the generator. Stored history persists. |
| Reports & exports | Download CSV or JSON and optionally Parquet. Replay an uncompressed CSV, JSON or JSONL event archive. Duplicate IDs are skipped while receipts exist. |
| System health | Check throughput, memory, CPU, availability, journal age, delayed rules and notification delivery. |
| User management | Add and manage organization users and review recent mutation audit entries. Available to administrators. |
| Settings | Set theme and update cadence in the current browser. Authenticated engineers and administrators can issue and revoke keys. |

## Investigate a backlog

Open **System health**. The local journal and rule counts refer to your organization. CPU and memory refer to the serving process. A five-second refresh samples each source separately. Never add the counts to estimate unique events.

- **Empty** means there is no active batch or pending delivery. **Unknown** alongside buffered events means an age cannot be established. Undated entries from older journal versions keep the age unknown until they drain.
- **Longest delay** measures the oldest due rule deadline. A rule awaiting repair may have a future retry even when no checks are due. Follow the [repair procedure](operations.md#repair-a-deferred-check).
- **Oldest pending** measures time since notification creation. It includes retries and leased work. Check failed notifications separately. Before a resend, reconcile the original delivery ID with the operator.

## Live display and reconnects

**Settings → Live refresh** changes how often the browser paints a pending batch, from 250 ms to 5 s. The subscription stays connected. Each interval retains up to 1,200 arriving frames. The visible window keeps up to 1,200 unique event IDs in event-time order, with browser timestamp precision of one millisecond. The last version of a repeated ID wins. A slow history request preserves frames merged during the read.

The dashboard requests recent history on reconnect, every minute while connected and every five seconds while disconnected in a foreground tab. An invalid frame closes the stream and starts a reconnect. Large bursts, suspended tabs and network gaps can exceed both windows. Use history or export to reconcile a time interval. The display provides no delivery guarantee.

## Browse a large registry

The overview and shared selectors load up to 5,000 devices and 5,000 sensors. A banner links to **Devices** and **Sensor explorer** when either list reaches its limit. These two pages search the whole organization, display 50 entries at a time and load the next page by ID. Use **Previous** to revisit an earlier page. Changing the search restarts at page one. New entries can sort before the current page. See [the registry API](api.md#registry-pagination).

Open a device to see its sensors and register a sensor specifically on that device. The shared live buffer holds up to 1,200 readings across the organization. **No recent sample** means the sensor is missing from this window. Open the sensor to request its latest 100 readings and merge them with live results. For older history or independent reconciliation use the [history API](api.md#routing-and-responses). A reconnect reconciles recent events by ID. Large tables and hourly heatmaps can scroll within their panels. Authentication and role restrictions apply at the API.

![Live process metrics for a demonstration](../assets/health.png)

## Small screens

All pages are tested in Chromium at 1440, 820 and 390 CSS pixels. Open the navigation drawer with **Open menu**. Use Tab or Shift+Tab to cycle through links. Escape returns focus to the trigger and choosing a view moves focus to its content. A mobile chart can be pinch-zoomed where supported. The screenshots are from a running simulated session. Counts, times and sensor values change across runs.

<img alt="Mobile overview" src="../assets/phone.png" width="320">
<img alt="Signal filter preview on a phone" src="../assets/signals-phone.png" width="320">
