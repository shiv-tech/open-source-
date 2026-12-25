import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileCheck2, Info } from "lucide-react";
import { csrf, checkResponse } from "./api";
import type { Plant } from "./plant";
import { RegistryOptions, Heading } from "./components";
import { field, Form, TimeFields, timeRange } from "./Forms";

type Receipt = {
  stored: number;
  duplicates: number;
  quarantined: number;
  dropped: number;
  buffered: number;
};
export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  try {
    document.body.appendChild(a);
    a.click();
  } finally {
    a.remove();
    // Allow the navigation to start before releasing the blob.
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}

async function download(f: FormData) {
  const query = timeRange(f);
  const fmt = field(f, "format");
  if (field(f, "sensor")) query.set("sensor_id", field(f, "sensor"));
  query.set("format", fmt);
  query.set("limit", field(f, "limit"));
  query.set("compress", String(f.has("gzip")));
  const response = await fetch("/api/v1/export?" + query.toString());
  await checkResponse(response, "export");
  const blob = await response.blob();
  saveBlob(blob, "measurements." + fmt + (f.has("gzip") ? ".gz" : ""));
  return { records: response.headers.get("X-Row-Count"), bytes: blob.size };
}
async function replay(f: FormData): Promise<Receipt> {
  const file = f.get("archive");
  if (!(file instanceof File) || !file.size || file.size > 4 * 1024 ** 2)
    throw new Error("Select a nonempty archive up to 4 MiB");
  const fmt = file.name.split(".").at(-1)?.toLowerCase();
  if (!fmt || !["csv", "json", "jsonl"].includes(fmt))
    throw new Error("Select an uncompressed CSV, JSON or JSONL file");
  const response = await fetch("/api/v1/replay?format=" + fmt, {
    method: "POST",
    headers: { ...csrf(), "Content-Type": "application/octet-stream" },
    body: file,
  });
  await checkResponse(response, "replay");
  return response.json();
}
export function ReportsPage({ plant }: { plant: Plant }) {
  const client = useQueryClient();
  const exportData = useMutation({ mutationFn: download });
  const upload = useMutation({
    mutationFn: replay,
    onSuccess: () => void client.invalidateQueries(),
  });
  const result = upload.data;
  return (
    <>
      <Heading
        title="Reports & exports"
        subtitle="Save a time range or replay an event archive"
      />
      <section className="panel padded">
        <h2>Export measurements</h2>
        <p>
          Oldest first, including raw measurements and processed values. Leave
          the time fields blank to use the available history.
        </p>
        <Form
          label="Download archive"
          error={exportData.error}
          busy={exportData.isPending}
          onSubmit={exportData.mutate}
        >
          <label>
            Sensor
            <select name="sensor">
              <option value="">All sensors</option>
              <RegistryOptions items={plant.sensors} />
            </select>
          </label>
          <label>
            Format
            <select name="format">
              <option value="csv">CSV</option>
              <option value="json">JSON</option>
              {plant.metrics?.features.parquet && (
                <option value="parquet">Parquet · Zstandard</option>
              )}
            </select>
          </label>
          <TimeFields />
          <label>
            Maximum rows
            <input
              required
              type="number"
              name="limit"
              min={1}
              max={100000}
              defaultValue={10000}
            />
          </label>
          <label className="check">
            <input type="checkbox" name="gzip" />
            Compress with gzip
          </label>
        </Form>
        {exportData.data && (
          <div className="notice" role="status">
            <FileCheck2 size={17} />
            Exported {exportData.data.records} rows ·{" "}
            {exportData.data.bytes.toLocaleString()} bytes
          </div>
        )}
        {!plant.metrics?.features.parquet && (
          <small>
            Install the optional parquet extra for columnar exports.
          </small>
        )}
      </section>
      {plant.configure && (
        <section className="panel padded">
          <h2>Replay archive</h2>
          <p>
            Replay raw events for registered sensors through the current
            pipelines. Use an uncompressed UTF-8 file with at most 5,000 events
            and 4 MiB.
          </p>
          <div className="notice mb-4">
            <Info size={16} />
            Existing event IDs are skipped. New events can open alerts and
            affect rolling state.
          </div>
          <Form
            label="Replay events"
            error={upload.error}
            busy={upload.isPending}
            onSubmit={upload.mutate}
          >
            <label className="full">
              CSV, JSON or JSONL
              <input
                type="file"
                name="archive"
                required
                accept=".csv,.json,.jsonl"
              />
            </label>
          </Form>
          {result && (
            <div className="notice" role="status">
              Stored {result.stored} · Duplicates {result.duplicates} ·
              Quarantined {result.quarantined} · Dropped {result.dropped} ·
              Buffered {result.buffered}
            </div>
          )}
        </section>
      )}
    </>
  );
}
