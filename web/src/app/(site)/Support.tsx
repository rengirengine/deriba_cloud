import { Operator } from "./Operator";

/** The support page of the website and of the dashboard. The base is / or /app/. */
export function Support({ base, children }: { base: string; children?: React.ReactNode }) {
  return (
    <>
      <h1>Support</h1>
      <p>
        In the help pages, you can read how to <a href={`${base}help/troubleshooting/`}>solve common problems with Deriba</a>, how to{" "}
        <a href={`${base}help/repairs/#undo-a-repair`}>undo a repair</a> and how to{" "}
        <a href={`${base}help/install/#remove-deriba`}>remove Deriba from your Mac</a>.
      </p>

      <h2>Contact us</h2>
      <p>
        If the help pages do not answer your question, write us an e-mail. Describe what you did and what happened afterwards, and include
        the versions of Deriba and macOS on your Mac.
      </p>
      <Operator />
      {children}
    </>
  );
}
