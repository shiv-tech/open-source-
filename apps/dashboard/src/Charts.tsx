import { useEffect, useMemo, useRef } from "react";
import {
  init,
  use as registerCharts,
  type ECharts,
  type EChartsCoreOption,
} from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { LineChart } from "echarts/charts";
import {
  AriaComponent,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
} from "echarts/components";
import { clock, type Reading } from "./api";

registerCharts([
  CanvasRenderer,
  LineChart,
  GridComponent,
  TooltipComponent,
  DataZoomComponent,
  AriaComponent,
]);
export function Chart({
  option,
  label,
  height = 270,
}: {
  option: EChartsCoreOption;
  label: string;
  height?: number;
}) {
  const node = useRef<HTMLDivElement>(null),
    graph = useRef<ECharts | null>(null);
  useEffect(() => {
    const el = node.current!;
    const chart = init(el, undefined, { renderer: "canvas" });
    graph.current = chart;
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      chart.dispose();
      graph.current = null;
    };
  }, []);
  useEffect(() => {
    graph.current?.setOption(option, {
      replaceMerge: ["series", "yAxis"],
      lazyUpdate: true,
    });
  }, [option]);
  return (
    <div
      role="img"
      aria-label={label}
      ref={node}
      style={{ height, width: "100%", minWidth: 0 }}
    />
  );
}
export type Trace = {
  name: string;
  unit: string;
  rows: Reading[];
  color: string;
};
export function Trend({
  traces,
  height = 270,
}: {
  traces: Trace[];
  height?: number;
}) {
  const option = useMemo(
    () => ({
      animation: false,
      useUTC: true,
      aria: { enabled: true },
      grid: { left: 12, right: 10, top: 18, bottom: 4, containLabel: true },
      tooltip: {
        trigger: "axis",
        renderMode: "richText",
        confine: true,
        backgroundColor: "#132232",
        borderColor: "#304559",
        textStyle: { color: "#e7ecf1", fontSize: 12 },
        axisPointer: {
          type: "line",
          lineStyle: { color: "#718194", type: "dashed" },
        },
      },
      xAxis: {
        type: "time",
        splitNumber: 5,
        boundaryGap: false,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: "#8596aa",
          fontSize: 11,
          margin: 14,
          hideOverlap: true,
          formatter: clock,
        },
        splitLine: { show: false },
      },
      yAxis: traces.map(({ unit }, i) => ({
        type: "value",
        scale: true,
        splitNumber: 4,
        position: i ? "right" : "left",
        axisLabel: {
          color: "#899aaf",
          fontSize: 11,
          formatter: (v: number) => Number(v.toPrecision(5)) + " " + unit,
        },
        splitLine: {
          show: i === 0,
          lineStyle: { color: "rgba(136,159,185,.17)", type: "dashed" },
        },
      })),
      dataZoom: [
        {
          type: "inside",
          filterMode: "none",
          zoomOnMouseWheel: "ctrl",
          moveOnMouseMove: true,
        },
      ],
      series: traces.map(({ name, color, rows, unit }, i) => ({
        id: name + String(i),
        name,
        type: "line",
        smooth: 0.18,
        showSymbol: false,
        connectNulls: false,
        yAxisIndex: i,
        itemStyle: { color },
        lineStyle: { width: 2, color },
        areaStyle: {
          color: {
            type: "linear",
            x: 0,
            y: 0,
            x2: 0,
            y2: 1,
            colorStops: [
              { offset: 0, color: color + "38" },
              { offset: 1, color: color + "00" },
            ],
          },
        },
        data: rows.map((r) => [
          Date.parse(r.raw.timestamp),
          r.unit === unit ? r.value : null,
        ]),
      })),
    }),
    [traces],
  );
  return (
    <Chart
      label={"Time series for " + traces.map((t) => t.name).join(" and ")}
      height={height}
      option={option}
    />
  );
}
export function Sparkline({
  rows,
  color,
  id,
}: {
  rows: Reading[];
  color: string;
  id: string;
}) {
  const points = rows
    .map((r) => r.value)
    .filter((v): v is number => v !== null);
  if (points.length < 2) return <div className="spark" />;
  const lo = Math.min(...points),
    range = Math.max(...points) - lo;
  const path = points
    .map(
      (v, i) =>
        (i === 0 ? "M" : "L") +
        (i * 260) / (points.length - 1) +
        " " +
        (range ? 42 - ((v - lo) * 36) / range : 25),
    )
    .join(" ");
  return (
    <svg
      className="spark"
      viewBox="0 0 260 56"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={"grad-" + id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".26" />
          <stop offset="1" stopColor={color} stopOpacity=".01" />
        </linearGradient>
      </defs>
      <path d={path + " L260 56 L0 56 Z"} fill={"url(#grad-" + id + ")"} />
      <path
        d={path}
        stroke={color}
        fill="none"
        strokeWidth="1.8"
        vectorEffect="non-scaling-stroke"
        strokeLinejoin="round"
      />
    </svg>
  );
}
