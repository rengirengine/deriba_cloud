"use client";

import { type ReactNode, useEffect, useRef } from "react";

/** Restores the keyboard focus when its element disappears, for example a button after the click. The surrounding
 * article or section receives the focus, or otherwise the main heading. */
export function Main({ children }: { children: ReactNode }) {
  const main = useRef<HTMLElement>(null);

  useEffect(() => {
    const element = main.current!;
    let places: HTMLElement[] = [];
    const keep = ({ target }: Event) => {
      const focused = target as HTMLElement;
      const around = focused.closest<HTMLElement>("article, section");
      places = around ? [focused, around] : [focused];
    };
    // A click on an empty area removes the focus intentionally. Dialogs are outside of <main>.
    const forget = ({ target }: Event) => {
      if (!(target as Element).closest(".behind-dialog")) places = [];
    };
    const restore = () => {
      if (places.length === 0 || document.activeElement !== document.body) return;
      const place = places.find((place) => place.isConnected) ?? element.querySelector("h1");
      if (!place) return;
      if (place.tabIndex < 0) place.tabIndex = -1;
      place.focus();
    };
    const observer = new MutationObserver(restore);
    element.addEventListener("focusin", keep);
    document.addEventListener("pointerdown", forget);
    // While a dialog is open, the page is inert and cannot receive the focus.
    observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["inert"] });
    return () => {
      element.removeEventListener("focusin", keep);
      document.removeEventListener("pointerdown", forget);
      observer.disconnect();
    };
  }, []);

  return (
    <main id="content" ref={main} tabIndex={-1}>
      {children}
    </main>
  );
}
