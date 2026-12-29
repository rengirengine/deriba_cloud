import { useCallback, useEffect, useRef, useState } from "react";
import { get, type Refused } from "./api";

/** Reads a document repeatedly while the page is visible. Without a path, it does not read anything.
 * The pause in seconds can depend on the document, for example to read more often during a repair. */
export function usePolled<Document>(path: string | undefined, pause: number | ((document?: Document) => number)) {
  const [found, setFound] = useState<{ document: Document; path: string | undefined; at: number }>();
  const document = found?.document;
  const seconds = typeof pause === "number" ? pause : pause(document);
  const [{ problem, isMissing }, setFailure] = useState({ problem: "", isMissing: false });
  // Slow answers can arrive after later ones, so the requests have numbers.
  const started = useRef(0);
  const oldest = useRef(0);

  const poll = useCallback(async () => {
    if (!path) return;
    const number = ++started.current;
    const isLate = () => number < oldest.current;
    try {
      const document = await get<Document>(path);
      if (isLate()) return;
      oldest.current = number;
      setFound({ document, path, at: Date.now() });
      setFailure({ problem: "", isMissing: false });
    } catch (refused) {
      const { message, status } = refused as Refused;
      if (!isLate()) setFailure({ problem: message, isMissing: status === 404 });
    }
  }, [path]);

  /** Reads the document after a change, and ignores the answers to earlier requests. */
  const read = useCallback(() => {
    oldest.current = started.current + 1;
    return poll();
  }, [poll]);

  /** Displays a document that another request has returned. */
  const put = useCallback(
    (document: Document) => {
      oldest.current = started.current + 1;
      setFound({ document, path, at: Date.now() });
    },
    [path],
  );

  // The state changes only after the answer of the server.
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => void read(), [read]);

  useEffect(() => {
    const pollIfVisible = () => {
      if (!window.document.hidden) void poll();
    };
    const timer = setInterval(pollIfVisible, seconds * 1000);
    window.document.addEventListener("visibilitychange", pollIfVisible);
    return () => {
      clearInterval(timer);
      window.document.removeEventListener("visibilitychange", pollIfVisible);
    };
  }, [poll, seconds]);

  /** isOld is true while the document still belongs to the previous path. */
  return { document, isOld: found !== undefined && found.path !== path, readAt: found?.at ?? 0, problem, isMissing, read, put };
}
