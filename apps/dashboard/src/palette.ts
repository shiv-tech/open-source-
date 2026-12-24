import { createContext, useContext } from "react";

// Canvas needs concrete color values. Keep each trace readable on its panel.
function palette(label: string, accents: string[]) {
  return {
    color: (index: number) => accents[index % accents.length],
    label,
    axis: {
      axisLabel: { color: label, hideOverlap: true },
      splitLine: {
        lineStyle: { color: "rgba(135,153,173,.2)", type: "dashed" },
      },
    },
  };
}
export const graphite = palette("#a1b1c4", [
  "#21d4c4",
  "#a78bfa",
  "#58aaff",
  "#f6ad53",
  "#ef7184",
  "#70ce84",
]);
export const daylight = palette("#465c72", [
  "#007269",
  "#7040bc",
  "#145dad",
  "#994b03",
  "#b12348",
  "#176e36",
]);
export const Palette = createContext(graphite);
export const usePalette = () => useContext(Palette);
