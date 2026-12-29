import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { type Block, PAGES, type Span, sectionsOf } from "./pages";
import styles from "./wiki.module.css";

interface Route {
  params: Promise<{ page: string }>;
}

/** Next.js creates one file for each of these pages. */
export const generateStaticParams = () => PAGES.map(({ name }) => ({ page: name }));

const find = async ({ params }: Route) => {
  const { page: name } = await params;
  return PAGES.find((page) => page.name === name) ?? notFound();
};

export async function generateMetadata(route: Route): Promise<Metadata> {
  const { title, summary } = await find(route);
  return { title, description: summary };
}

interface WikiPageProps {
  name: string;
  /** The address of the list of pages, such as /help/. */
  base: string;
}

export const pageAt = (base: string) =>
  async function HelpPage(route: Route) {
    return <WikiPage name={(await find(route)).name} base={base} />;
  };

export function WikiPage({ name, base }: WikiPageProps) {
  const page = PAGES.find((page) => page.name === name)!;
  return (
    <div className={styles.page}>
      <article className={styles.article}>
        <p>
          <a href={base}>All help pages</a>
        </p>
        <h1>{page.title}</h1>
        {page.blocks.map((block, index) => (
          <WikiBlock key={index} block={block} base={base} />
        ))}
      </article>
      <nav className={styles.pages} aria-label="Help pages">
        {sectionsOf(PAGES).map(([section, pages]) => (
          <div key={section}>
            <h2>{section}</h2>
            <ul className={styles.links}>
              {pages.map(({ name, title }) => (
                <li key={name}>
                  <a href={`${base}${name}/`} aria-current={name === page.name ? "page" : undefined}>
                    {title}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </nav>
    </div>
  );
}

function WikiBlock({ block, base }: { block: Block; base: string }) {
  const show = (spans: Span[]) => <Spans spans={spans} base={base} />;
  switch (block.kind) {
    case "heading": {
      const Heading = block.level === 2 ? "h2" : "h3";
      return <Heading id={block.id}>{show(block.text)}</Heading>;
    }
    case "paragraph":
      return <p>{show(block.text)}</p>;
    case "quote":
      return <blockquote>{show(block.text)}</blockquote>;
    case "list": {
      const List = block.is_ordered ? "ol" : "ul";
      return (
        <List>
          {block.items.map((item, index) => (
            <li key={index}>{show(item)}</li>
          ))}
        </List>
      );
    }
    case "code":
      // Keyboard users can scroll long lines after they have focused the element.
      return (
        <pre tabIndex={0}>
          <code>{block.code}</code>
        </pre>
      );
    case "table": {
      const [header, ...rows] = block.rows;
      const name = header!.map((cell) => cell.map(({ text }) => text).join("")).join(", ");
      return (
        <div className={styles.table} tabIndex={0} role="group" aria-label={`Table: ${name}`}>
          <table>
            <thead>
              <tr>
                {header!.map((cell, index) => (
                  <th key={index} scope="col">
                    {show(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={index}>
                  {row.map((cell, index) => (
                    <td key={index}>{show(cell)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    }
  }
}

/** The pages of the website that the dashboard also contains. */
const IN_DASHBOARD: Record<string, string> = {
  "/support/": "/app/support/",
  "/privacy/": "/app/privacy/",
  "/companies/pricing/": "/app/pricing/",
};

function Spans({ spans, base }: { spans: Span[]; base: string }) {
  const isInDashboard = base.startsWith("/app/");
  return spans.map((span, index) => {
    const text = span.is_code ? <code>{span.text}</code> : span.is_strong ? <strong>{span.text}</strong> : span.text;
    const anchor = span.anchor ? `#${span.anchor}` : "";
    const address = (isInDashboard && IN_DASHBOARD[span.url ?? ""]) || (span.url ?? (span.page ? `${base}${span.page}/${anchor}` : anchor));
    return address ? (
      <a key={index} href={address}>
        {text}
      </a>
    ) : (
      <span key={index}>{text}</span>
    );
  });
}
