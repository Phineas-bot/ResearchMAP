import { requestJson } from "../../api/client";

/** RM-118: an answer from the user guide to a signed-in person's question. */
export interface HelpAnswer {
  /** answer: from the guide; not_covered: the guide doesn't say; about_account: the
   * question is about the person's own records, which the assistant can't see. */
  kind: "answer" | "not_covered" | "about_account";
  /** Plain sentences with **bold** screen and button names. */
  answer: string;
  sections: { id: string; title: string }[];
  guide_version: string;
  cached: boolean;
}

export function askGuide(
  csrfToken: string,
  question: string,
): Promise<HelpAnswer> {
  return requestJson<HelpAnswer>("/api/v1/guide/questions", {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
    body: { question },
  });
}
