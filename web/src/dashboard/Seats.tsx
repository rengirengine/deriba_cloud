import { type FormEvent, useId, useState } from "react";
import { euros, SEAT_PRICE } from "@/prices";
import { goTo, type PlanInSettings } from "./api";
import { Confirmed } from "./DialogButton";
import { Problem, Status } from "./parts";
import { longDay } from "./times";
import { useClick } from "./useClick";

/** The server refuses larger orders. */
const MOST_SEATS = 10_000;

const seatsOf = (seats: number) => (seats === 1 ? "1 seat" : `${seats.toLocaleString("en-US")} seats`);
const monthly = (seats: number) => `${euros(seats * SEAT_PRICE)} per month`;

export const SEATS_REQUESTED = "The number of seats will change as soon as Paddle has confirmed the change.";

interface SeatsProps {
  company: number;
  zone: string;
  plan: PlanInSettings;
  /** Changes the number of paid seats. */
  onChange: (seats: number) => Promise<unknown>;
}

/** The seats of a company. Paddle manages the invoices and the payment method. */
export function SeatsOfCompany({ company, zone, plan, onChange }: SeatsProps) {
  const { isSending, problem, click } = useClick();
  const isPaying = plan.state === "active" || plan.state === "past_due";
  // Paddle does not change canceled subscriptions or subscriptions with a late payment.
  const isFixed = plan.state === "past_due" || (plan.state === "active" && plan.ends !== null);

  if (plan.state === "alpha")
    return (
      <p>
        Deriba is free during the alpha{plan.alpha_ends && `, which ends on ${longDay(plan.alpha_ends, zone)},`} and during the subsequent
        trial of 30 days. {!plan.alpha_ends && "We will inform the owners by e-mail 30 days before the alpha ends. "}You can buy seats in
        this section as soon as the alpha has ended. After the trial, your company requires one seat per Mac.{" "}
        <a href="/app/pricing/">View the prices</a>
      </p>
    );
  return (
    <>
      <p>{stateOf(plan, zone)}</p>
      {plan.state !== "trial" && plan.notice && <p>{plan.notice}</p>}
      {plan.has_invoices && (
        <>
          {problem && <Problem>{problem}</Problem>}
          <div className="buttons">
            <button
              type="button"
              className="button"
              aria-disabled={isSending}
              onClick={() => click(() => goTo("/plan/portal", { company_id: company }))}
            >
              Manage payment and invoices
            </button>
          </div>
          {isPaying && !plan.ends && (
            <p className="secondary">
              On the page of our reseller Paddle, you can change the payment method, download the invoices and cancel the seats. Canceled
              seats remain active until the end of the paid month.
            </p>
          )}
        </>
      )}
      {!isFixed && <SeatsForm company={company} plan={plan} onChange={onChange} />}
    </>
  );
}

function stateOf({ state, seats, macs_used, trial_ends, renews, ends }: PlanInSettings, zone: string): string {
  const has = `Your company has ${macs_used === 1 ? "1 Mac" : `${macs_used} Macs`}`;
  if (state === "trial") {
    const free = `can use Deriba without paying until the trial ends on ${longDay(trial_ends!, zone)}.`;
    if (macs_used === 0) return `Your company ${free}`;
    return `${has} and ${free} If you do not buy seats, your Macs are hidden in this dashboard 14 days after the end of the trial. Deriba continues to repair the connections of these Macs and to store their measurements.`;
  }
  if (!seats) {
    const end = ends
      ? `The seats of your company ended on ${longDay(ends, zone)}.`
      : state === "ended"
        ? "The seats of your company are no longer active, because Paddle has paused the subscription."
        : "The trial of your company has ended.";
    return macs_used > 0 ? `${end} ${has} without a seat.` : end;
  }
  const paid = `${has} and ${seatsOf(seats)}.`;
  if (ends)
    return `${paid} You have canceled the seats, which remain active until ${longDay(ends, zone)}. Afterwards, you can buy new seats.`;
  return renews ? `${paid} Paddle will charge the next month on ${longDay(renews, zone)}.` : paid;
}

function SeatsForm({ company, plan, onChange }: Omit<SeatsProps, "zone">) {
  const { isSending, problem, click } = useClick();
  const id = useId();
  // Undefined until the person types something, because the seats can change while the page is open.
  const [typed, setTyped] = useState<string>();
  // The number that Paddle has not confirmed yet.
  const [requested, setRequested] = useState<number>();
  if (requested !== undefined && requested === plan.seats) setRequested(undefined);
  const isPaying = plan.state === "active";
  const least = Math.max(plan.macs_used, 1);
  // The form suggests the missing seats if the company has more Macs than seats.
  const seats = Number(typed ?? Math.max(plan.seats ?? 0, least));
  const isValid = Number.isInteger(seats) && seats >= least && seats <= MOST_SEATS;
  const mistake =
    seats > MOST_SEATS
      ? `Contact us if your company requires more than ${seatsOf(MOST_SEATS)}.`
      : `Enter a whole number of at least ${least}${plan.macs_used > 1 ? ", because your company requires one seat per Mac" : ""}.`;

  function submit(event: FormEvent) {
    event.preventDefault();
    // The Enter key also submits forms without a submit button.
    if (isPaying) return;
    // The address of the payment page does not contain the company, which its link back to the settings requires.
    sessionStorage.setItem("deriba.paying_company", String(company));
    void click(() => goTo("/plan/checkout", { company_id: company, seats }));
  }

  return (
    <form className="flow" onSubmit={submit}>
      <div className="field">
        <label htmlFor={id}>Number of seats</label>
        <p id={`${id}-hint`} className="secondary">
          One seat covers one Mac and costs {monthly(1)} or the equivalent in your currency.
        </p>
        <div className="control">
          <input
            id={id}
            type="number"
            required
            min={least}
            max={MOST_SEATS}
            step={1}
            autoComplete="off"
            value={typed ?? seats}
            onChange={(event) => setTyped(event.target.value)}
            aria-describedby={`${id}-hint ${id}-price`}
          />
        </div>
      </div>
      <p id={`${id}-price`} role="status">
        {isValid ? `${seatsOf(seats)}: ${monthly(seats)}` : mistake}
      </p>
      {plan.state === "trial" && <p>If you buy seats now, your trial ends and you pay for the first month immediately.</p>}
      {problem && <Problem>{problem}</Problem>}
      <div className="buttons">
        {!isPaying ? (
          <button type="submit" className="button" aria-disabled={isSending}>
            Continue to payment
          </button>
        ) : (
          isValid &&
          seats !== plan.seats && (
            <Confirmed
              label="Change seats"
              className="button"
              title={`Change to ${seatsOf(seats)}?`}
              yes="Change seats"
              onYes={async () => {
                await onChange(seats);
                setTyped(undefined);
                setRequested(seats);
              }}
            >
              Your company will pay {monthly(seats)} or the equivalent in your currency. Paddle immediately{" "}
              {seats > (plan.seats ?? 0) ? "charges" : "credits"} the difference for the rest of the paid month.
            </Confirmed>
          )
        )}
        <Status>{requested && SEATS_REQUESTED}</Status>
      </div>
      <p className="secondary">
        <a href="/app/support/">Contact us</a> for a discount if your company requires many seats.
      </p>
    </form>
  );
}
