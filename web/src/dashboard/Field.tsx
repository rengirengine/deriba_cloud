import { type FormEvent, useId, useState } from "react";
import { Status } from "./parts";
import { useClick } from "./useClick";

interface FieldProps {
  label: string;
  hint?: string;
  type?: "text" | "email" | "number" | "password" | "url";
  initial?: string;
  /** The accessible name of the button, because a page can contain several buttons with the text "Save". */
  save: string;
  /** Displays a menu instead of a text field. */
  options?: string[];
  onSave: (value: string) => Promise<unknown>;
}

/** A single value with its own button. */
export function Field({ label, hint, type = "text", initial = "", save, options, onSave }: FieldProps) {
  const { isSending, isDone, problem, click } = useClick();
  const [typed, setTyped] = useState<string>();
  const id = useId();
  const value = typed ?? initial;
  const isSame = value.trim() === initial;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (isSame) return;
    void click(async () => {
      await onSave(value.trim());
      setTyped(undefined);
    });
  }

  const control = {
    id,
    value,
    onChange: (event: { target: { value: string } }) => setTyped(event.target.value),
    "aria-describedby": [hint && `${id}-hint`, problem && `${id}-problem`].filter(Boolean).join(" ") || undefined,
    "aria-invalid": problem !== "",
  };
  return (
    <form className="field" onSubmit={submit}>
      <label htmlFor={id}>{label}</label>
      {hint && (
        <p id={`${id}-hint`} className="secondary">
          {hint}
        </p>
      )}
      <div className="control">
        {options ? (
          <select {...control}>
            {options.map((option) => (
              <option key={option} value={option}>
                {option.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        ) : (
          <input {...control} type={type} required autoComplete="off" step={type === "number" ? "any" : undefined} min={type === "number" ? 0 : undefined} />
        )}
        <button type="submit" className="button" aria-label={save} aria-disabled={isSending || isSame}>
          Save
        </button>
      </div>
      <p id={`${id}-problem`} role="alert" className="problem">
        {problem}
      </p>
      <Status>{isDone && typed === undefined && "Saved."}</Status>
    </form>
  );
}

interface ChoiceProps<Value extends string> {
  legend: string;
  /** Use this if a heading above contains the same text. */
  hidesLegend?: boolean;
  options: { value: Value; label: string }[];
  value: Value;
  onChange: (value: Value) => void;
}

/** Radio buttons. They do not save immediately, because the arrow keys select each option on the way. */
export function Choice<Value extends string>({ legend, hidesLegend, options, value, onChange }: ChoiceProps<Value>) {
  const name = useId();
  return (
    <fieldset className="choices">
      <legend className={hidesLegend ? "only-for-screen-readers" : undefined}>{legend}</legend>
      {options.map((option) => (
        <label key={option.value}>
          <input type="radio" name={name} checked={option.value === value} onChange={() => onChange(option.value)} />
          <span>{option.label}</span>
        </label>
      ))}
    </fieldset>
  );
}
