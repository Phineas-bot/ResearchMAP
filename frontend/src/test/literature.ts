import type {
  Literature,
  LiteratureSearch,
  LiteratureWork,
} from "../features/literature/api";
import { json } from "./api";

/** A published work as OpenAlex described it (recorded 15 October 2026). */
export function work(overrides: Partial<LiteratureWork> = {}): LiteratureWork {
  return {
    rank: 1,
    title:
      "Mobile money fraud detection using data analysis and visualization techniques",
    authors: ["Rizik M. H. Al-Sayyed", "Esraa Alhenawi", "Hadeel Alazzam"],
    author_count: 5,
    year: 2023,
    venue: "Multimedia Tools and Applications",
    cited_by_count: 63,
    doi: "https://doi.org/10.1007/s11042-023-16068-4",
    url: "https://doi.org/10.1007/s11042-023-16068-4",
    open_access_url: null,
    ...overrides,
  };
}

/** A finished search of revision 2 of proposal p1. */
export function search(
  overrides: Partial<LiteratureSearch> = {},
): LiteratureSearch {
  return {
    id: "s1",
    version_id: "v2",
    version_number: 2,
    status: "completed",
    failure_kind: null,
    failure_reference: null,
    provider: {
      id: "openalex",
      name: "OpenAlex",
      adapter_version: "openalex-works-v1",
    },
    query: {
      title: "Low-cost sensor networks for campus energy demand",
      keywords: ["energy demand", "sensor networks"],
      text: "Low-cost sensor networks for campus energy demand energy demand sensor networks",
    },
    requested_at: "2026-09-21T11:00:00Z",
    completed_at: "2026-09-21T11:00:04Z",
    total_results: 6734,
    works: [
      work(),
      work({
        rank: 2,
        title:
          "Fraud detection: A systematic literature review of graph-based anomaly detection approaches",
        authors: ["Tahereh Pourhabibi", "Kok-Leong Ong", "Booi Kam"],
        author_count: 3,
        year: 2020,
        venue: "Decision Support Systems",
        cited_by_count: 1451,
        doi: null,
        url: "https://openalex.org/W3016757214",
        open_access_url:
          "https://www.sciencedirect.com/science/article/pii/S0167923620300580/pdf",
      }),
    ],
    ...overrides,
  };
}

export function literature(
  value: LiteratureSearch | null,
  overrides: Partial<Literature> = {},
) {
  return () =>
    json(200, {
      enabled: true,
      reference_version_number: 2,
      search: value,
      ...overrides,
    } satisfies Literature);
}
