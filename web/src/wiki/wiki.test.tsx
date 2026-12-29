import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { PAGES } from "./pages";
import { WikiList } from "./WikiList";
import { WikiPage } from "./WikiPage";

test.each(PAGES.map(({ name }) => name))("the help page %s is accessible, and its links lead to existing headings", async (name) => {
  const { container } = render(<WikiPage name={name} base="/help/" />);
  const { violations } = await axe.run(container, { rules: { "color-contrast": { enabled: false }, region: { enabled: false } } });
  expect(violations).toEqual([]);
  expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  for (const link of within(screen.getByRole("article")).getAllByRole("link")) {
    const [, page, anchor] = /^(?:\/help\/(?:([a-z]+(?:-[a-z]+)*)\/)?)?(?:#(.+))?$/.exec(link.getAttribute("href")!) ?? [];
    const target = PAGES.find((candidate) => candidate.name === (page ?? name))!;
    expect(target).toBeDefined();
    if (anchor) expect(target.blocks).toContainEqual(expect.objectContaining({ kind: "heading", id: anchor }));
  }
});

// Other pages of the website link to these addresses.
test("the pages that the website links to exist", () => {
  expect(PAGES.map(({ name }) => name)).toEqual(expect.arrayContaining(["install", "repairs", "troubleshooting"]));
});

test("the search finds pages by all words of their text", async () => {
  render(<WikiList base="/app/help/" first={["Companies"]} />);
  expect(screen.getAllByRole("heading", { level: 2 })[0]?.textContent).toBe("Companies");
  const search = screen.getByRole("searchbox", { name: "Search the help pages" });
  await userEvent.type(search, "Caffeinate lid");
  expect(screen.getByRole("status").textContent).toBe(`1 of ${PAGES.length} help pages`);
  expect(screen.getByRole("link").getAttribute("href")).toBe("/app/help/laptops/");
  await userEvent.type(search, " zebra");
  expect(screen.getByRole("status").textContent).toBe("None of the help pages contain all of these words.");
});
