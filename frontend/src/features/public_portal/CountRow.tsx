import { Link } from "react-router-dom";

import type { PublicCount } from "./api";

/** A plain number, read aloud as "74 published works". */
export function Count({ value }: { value: number }) {
  return (
    <span className="home-count">
      {value}{" "}
      <span className="visually-hidden">
        published {value === 1 ? "work" : "works"}
      </span>
    </span>
  );
}

/** A name and its number of published works, opening the search filtered to it. */
export function CountRow({ to, name, count }: PublicCount & { to: string }) {
  return (
    <Link className="count-row" to={to}>
      <span className="count-row__name">{name}</span> <Count value={count} />
    </Link>
  );
}
