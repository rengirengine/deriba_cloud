import { type ReactNode, useId } from "react";
import { Button } from "react-aria-components/Button";
import { Dialog, DialogTrigger } from "react-aria-components/Dialog";
import { Heading } from "react-aria-components/Heading";
import { Modal, ModalOverlay } from "react-aria-components/Modal";
import { Problem } from "./parts";
import { useClick } from "./useClick";

interface DialogButtonProps {
  label: string;
  /** The accessible name, if several buttons have the same label. */
  name?: string;
  className: string;
  title: string;
  /** The id of the text that describes the consequences. */
  warning?: string;
  /** Receives the Cancel button and a function that closes the dialog. */
  children: (cancel: ReactNode, close: () => void) => ReactNode;
}

/** A button that opens a dialog. The Escape key closes the dialog, and the focus returns to the button. */
export function DialogButton({ label, name, className, title, warning, children }: DialogButtonProps) {
  return (
    <DialogTrigger>
      <Button className={className} aria-label={name}>
        {label}
      </Button>
      <ModalOverlay className="behind-dialog">
        <Modal className="dialog">
          <Dialog role={warning ? "alertdialog" : "dialog"} aria-describedby={warning} className="flow">
            {({ close }) => (
              <>
                <Heading slot="title" level={2}>
                  {title}
                </Heading>
                {children(
                  // In a warning, Cancel receives the focus first, so that holding Enter does not confirm it.
                  <Button className="button" autoFocus={warning !== undefined} onPress={close}>
                    Cancel
                  </Button>,
                  close,
                )}
              </>
            )}
          </Dialog>
        </Modal>
      </ModalOverlay>
    </DialogTrigger>
  );
}

interface ConfirmedProps extends Omit<DialogButtonProps, "children" | "warning"> {
  /** The consequences. */
  children: ReactNode;
  /** The label of the button that confirms. */
  yes: string;
  onYes: () => Promise<unknown>;
}

/** A button that asks for confirmation. */
export function Confirmed({ children, yes, onYes, ...button }: ConfirmedProps) {
  const { isSending, problem, click } = useClick();
  const consequence = useId();
  return (
    <DialogButton {...button} warning={consequence}>
      {(cancel, close) => (
        <>
          <p id={consequence}>{children}</p>
          {problem && <Problem>{problem}</Problem>}
          <div className="buttons">
            {cancel}
            <button
              type="button"
              className="button danger"
              aria-disabled={isSending}
              onClick={() =>
                click(async () => {
                  await onYes();
                  close();
                })
              }
            >
              {yes}
            </button>
          </div>
        </>
      )}
    </DialogButton>
  );
}
