import { Link } from "react-router-dom";

import { useInstitution } from "../design/institution";
import { BrandMark } from "./Icon";

/** Institution slot (logo or name) beside the ResearchMAP product name. */
export function Brand({ home }: { home?: string }) {
  const institution = useInstitution();
  const product = (
    <>
      <BrandMark />
      <span>ResearchMAP</span>
    </>
  );

  return (
    <div className="brand">
      {institution.logoUrl ? (
        <img
          className="brand__logo"
          src={institution.logoUrl}
          alt={institution.name ?? ""}
        />
      ) : institution.name ? (
        <span className="brand__institution">{institution.name}</span>
      ) : null}
      {institution.logoUrl || institution.name ? (
        <span className="brand__divider" aria-hidden="true" />
      ) : null}
      {home ? (
        <Link to={home} className="brand__product">
          {product}
        </Link>
      ) : (
        <span className="brand__product">{product}</span>
      )}
    </div>
  );
}
