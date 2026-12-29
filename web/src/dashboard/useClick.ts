import { useState } from "react";

/** Runs one request at a time and keeps the reason of a failure until the next click. */
export function useClick() {
  const [isSending, setSending] = useState(false);
  const [isDone, setDone] = useState(false);
  const [problem, setProblem] = useState("");

  async function click(action: () => Promise<unknown>) {
    if (isSending) return;
    setSending(true);
    setDone(false);
    setProblem("");
    try {
      await action();
      setDone(true);
    } catch (refused) {
      setProblem((refused as Error).message);
    } finally {
      setSending(false);
    }
  }

  return { isSending, isDone, problem, click };
}
