import { useMemo, useSyncExternalStore } from "react";

const CHANGED = "deriba.address";

/** The address of the page. It is undefined in the static export and during the first render. */
export function useAddress(): URL | undefined {
  const href = useSyncExternalStore(
    (onChange) => {
      window.addEventListener("popstate", onChange);
      window.addEventListener(CHANGED, onChange);
      return () => {
        window.removeEventListener("popstate", onChange);
        window.removeEventListener(CHANGED, onChange);
      };
    },
    () => location.href,
    () => undefined,
  );
  return useMemo(() => (href === undefined ? undefined : new URL(href)), [href]);
}

/** Stores filters in the address, so that shared links and the back button restore the same view. */
export function changeSearch(values: Record<string, string>) {
  const address = new URL(location.href);
  for (const [name, value] of Object.entries(values)) {
    if (value) address.searchParams.set(name, value);
    else address.searchParams.delete(name);
  }
  history.replaceState(null, "", address);
  window.dispatchEvent(new Event(CHANGED));
}
