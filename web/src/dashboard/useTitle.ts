import { useEffect } from "react";

/** Uses the text without its final period as the title of the tab, together with the name of the product. */
export function useTitle(text: string) {
  useEffect(() => {
    const title = text.replace(/\.$/, "");
    document.title = /\bDeriba\b/.test(title) ? title : `${title} - Deriba`;
  }, [text]);
}
