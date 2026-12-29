import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

document.documentElement.lang = "en";
// jsdom has no layout and no canvas.
Element.prototype.scrollIntoView = () => undefined;
HTMLCanvasElement.prototype.getContext = () => null;

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  history.replaceState(null, "", "/");
});
