import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Main } from "../Main";

function Page() {
  const [isThere, setThere] = useState(true);
  return (
    <>
      <Main>
        <h1>Page</h1>
        {isThere && <button onClick={() => setTimeout(() => setThere(false), 10)}>Remove</button>}
      </Main>
      <footer>Footer</footer>
    </>
  );
}

const pause = () => act(() => new Promise((resolve) => setTimeout(resolve, 30)));

test("the heading receives the focus of a removed button", async () => {
  render(<Page />);
  screen.getByRole("button").focus();
  await userEvent.keyboard("{Enter}");
  await pause();
  expect(document.activeElement).toBe(screen.getByRole("heading"));
});

test("a click outside of the content releases the focus", async () => {
  render(<Page />);
  await userEvent.click(screen.getByRole("button"));
  await userEvent.click(screen.getByText("Footer"));
  await pause();
  expect(document.activeElement).toBe(document.body);
});

test("the focus returns after a dialog has made the page active again", async () => {
  const { container } = render(<Page />);
  screen.getByRole("button").focus();
  // jsdom ignores the attribute "inert", so this focus() stands for the browser that refuses it.
  const focus = vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(() => undefined);
  container.setAttribute("inert", "");
  await userEvent.keyboard("{Enter}");
  await pause();
  expect(document.activeElement).toBe(document.body);
  focus.mockRestore();
  container.removeAttribute("inert");
  await pause();
  expect(document.activeElement).toBe(screen.getByRole("heading"));
});
