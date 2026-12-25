import { afterEach, expect, test, vi } from "vitest";
import { saveBlob } from "./Reports";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test.each([false, true])(
  "release the export link and URL after clicking (blocked=%s)",
  (blocked) => {
    vi.useFakeTimers();
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", {
      createObjectURL: () => "blob:local",
      revokeObjectURL,
    });
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        expect(this.isConnected).toBe(true);
        expect(this.download).toBe("measurements.csv");
        if (blocked) throw new Error("Downloads blocked");
      });
    const save = () => saveBlob(new Blob(["hello"]), "measurements.csv");
    if (blocked) expect(save).toThrow("Downloads blocked");
    else save();
    expect(click).toHaveBeenCalledOnce();
    expect(document.querySelector("a[download]")).toBeNull();
    expect(revokeObjectURL).not.toHaveBeenCalled();
    vi.advanceTimersByTime(30000);
    expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith("blob:local");
  },
);
