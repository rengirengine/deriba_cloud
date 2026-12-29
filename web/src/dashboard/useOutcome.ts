import { useEffect, useState } from "react";
import { type Outcome, repeated } from "./api";

/** The result of the last request on this page, including one that was repeated after a new sign-in. */
export function useOutcome() {
  const [outcome, setOutcome] = useState<Outcome>({ text: "", isProblem: false });
  useEffect(() => void repeated().then(setOutcome), []);
  return [outcome, setOutcome] as const;
}
