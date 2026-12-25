import { useState, useEffect } from "react";

export const refreshOptions = [250, 500, 1000, 2000, 5000];

export function usePreferences() {
  const [dark, setDark] = useState(
    () => localStorage.getItem("theme") !== "light",
  );
  const [refresh, setRefresh] = useState(() => {
    const stored = Number(localStorage.getItem("refresh"));
    return refreshOptions.includes(stored) ? stored : 500;
  });

  useEffect(() => {
    const theme = dark ? "dark" : "light";
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [dark]);
  useEffect(() => {
    localStorage.setItem("refresh", String(refresh));
  }, [refresh]);
  return { dark, setDark, refresh, setRefresh };
}
export type Preferences = ReturnType<typeof usePreferences>;
