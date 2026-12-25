export const clock = (date: string | number) =>
  new Date(date).toISOString().slice(11, 19);
export const format = (n: number | null | undefined, digits = 2) =>
  n == null
    ? "—"
    : n.toLocaleString("en-US", {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      });

export const stamp = (time: string) => time.slice(0, 19).replace("T", " ");
