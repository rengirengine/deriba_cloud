import type { ReactNode } from "react";
import styles from "./home.module.css";

/** Names with their explanations. The children are the last row. */
export function Rows({ rows, children }: { rows: string[][]; children?: ReactNode }) {
  return (
    <dl className={styles.rows}>
      {rows.map(([name, text]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{text}</dd>
        </div>
      ))}
      {children && <div>{children}</div>}
    </dl>
  );
}
