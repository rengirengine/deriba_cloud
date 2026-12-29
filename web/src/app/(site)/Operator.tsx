import operator from "../../../operator.json";
import styles from "./site.module.css";

/** The contact details from web/operator.json. `npm run check:release` fails while they are missing. */
export function Operator() {
  const { name, address, email } = operator;
  if (!name || !address || !email) {
    return <p>We will publish our contact details here when Deriba is released.</p>;
  }
  return (
    <address className={styles.operator}>
      {name}
      {"\n"}
      {address}
      {"\n"}
      <a href={`mailto:${email}`}>{email}</a>
    </address>
  );
}
