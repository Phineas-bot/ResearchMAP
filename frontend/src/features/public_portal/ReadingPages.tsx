import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect } from "react";
import { useLocation } from "react-router-dom";

import { useInstitution } from "../../design/institution";
import { ProblemNotice, Skeleton } from "../../ui/States";
import { getGuide, publicKeys } from "./api";
import { HelpAsk } from "../help/HelpAsk";
import { GuideMarkdown } from "./GuideMarkdown";
import { publicSiteFromEnv } from "./site";

/** When the privacy notice and terms were last changed (approved on #130). */
export const POLICIES_UPDATED = "15 October 2026";

interface ReadingSection {
  id: string;
  title: string;
  body: ReactNode;
}

/**
 * A long public text with a menu of its sections beside it (RM-116, approved on #130):
 * the user guide, the privacy notice and the terms of use. On phones the menu sits above.
 */
function ReadingPage({
  title,
  lead,
  menu,
  sections,
  intro,
}: {
  title: string;
  lead: string;
  menu: string;
  sections: readonly ReadingSection[];
  /** Shown between the heading and the first section, such as the help box. */
  intro?: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · ResearchMAP`;
  }, [title]);
  return (
    <div className="home-wrap reading">
      <nav className="reading__menu" aria-label={`${menu}: on this page`}>
        <p className="reading__menu-title">{menu}</p>
        <ul>
          {sections.map((section) => (
            <li key={section.id}>
              <a href={`#${section.id}`}>{section.title}</a>
            </li>
          ))}
        </ul>
      </nav>
      <article className="reading__text">
        <header className="reading__head">
          <h1>{title}</h1>
          <p>{lead}</p>
        </header>
        {intro ? <div className="reading__intro">{intro}</div> : null}
        {sections.map((section) => (
          <section
            key={section.id}
            className="reading__section"
            aria-labelledby={section.id}
          >
            <h2 id={section.id}>{section.title}</h2>
            {section.body}
          </section>
        ))}
      </article>
    </div>
  );
}

/** The institution's name and contacts, as the texts quote them. */
function useOperator() {
  const institution = useInstitution();
  const site = publicSiteFromEnv(import.meta.env);
  return {
    name: institution.name ?? "the university",
    address: site.contactAddress.join(", "),
    phone: site.contactPhone,
    email: site.contactEmail,
  };
}

function Ask({ email, phone }: { email: string | null; phone: string | null }) {
  if (!email && !phone) return <>contact the university</>;
  return (
    <>
      write to {email ? <a href={`mailto:${email}`}>{email}</a> : null}
      {email && phone ? " or call " : null}
      {!email && phone ? "call " : null}
      {phone ?? null}
    </>
  );
}

/**
 * The user guide (RM-116), read from the API since RM-118 so that the help assistant
 * answers from the same text. Its contacts stay here, from this site's settings.
 */
export function DocsPage() {
  const operator = useOperator();
  const guide = useQuery({
    queryKey: publicKeys.guide,
    queryFn: ({ signal }) => getGuide(signal),
    staleTime: 5 * 60 * 1000,
  });
  // The browser looks for a link's #section before the guide has loaded, so go to it
  // once the sections exist.
  const { hash } = useLocation();
  const loaded = guide.isSuccess;
  useEffect(() => {
    if (!loaded || hash.length < 2) return;
    document
      .getElementById(decodeURIComponent(hash.slice(1)))
      ?.scrollIntoView();
  }, [loaded, hash]);
  if (guide.isPending) {
    return (
      <div className="home-wrap reading">
        <Skeleton label="Loading the user guide…" rows={6} />
      </div>
    );
  }
  if (guide.isError) {
    return (
      <div className="home-wrap reading">
        <ProblemNotice
          error={guide.error}
          fallback="The user guide couldn't be loaded."
          onRetry={() => void guide.refetch()}
        />
      </div>
    );
  }
  const values = { mcp_endpoint: `${window.location.origin}/api/mcp` };
  return (
    <ReadingPage
      title={guide.data.title}
      lead={guide.data.lead}
      menu="User guide"
      intro={
        <HelpAsk
          contact={<Ask email={operator.email} phone={operator.phone} />}
        />
      }
      sections={[
        ...guide.data.sections.map((section) => ({
          id: section.id,
          title: section.title,
          body: <GuideMarkdown markdown={section.markdown} values={values} />,
        })),
        {
          id: "help",
          title: "Get help",
          body: (
            <p>
              To get help, <Ask email={operator.email} phone={operator.phone} />
              .
            </p>
          ),
        },
      ]}
    />
  );
}

/** The privacy notice (RM-116), approved on #130. */
export function PrivacyPage() {
  const operator = useOperator();
  return (
    <ReadingPage
      title="Privacy notice"
      lead={`Last updated ${POLICIES_UPDATED}`}
      menu="Privacy notice"
      sections={[
        {
          id: "who",
          title: "Who runs ResearchMAP",
          body: (
            <p>
              ResearchMAP is run by {operator.name}
              {operator.address ? `, ${operator.address}` : ""}. The university
              is responsible for the personal data in it. For any question or
              request about your data,{" "}
              <Ask email={operator.email} phone={null} />.
            </p>
          ),
        },
        {
          id: "keep",
          title: "What we keep",
          body: (
            <ul>
              <li>
                <strong>Your account:</strong> name, university email,
                department, roles, researcher type and, if you add it, your
                ORCID iD and profile visibility.
              </li>
              <li>
                <strong>Signing in:</strong> your password, stored only as a
                secure hash; one-time sign-in codes; and the session that keeps
                you signed in.
              </li>
              <li>
                <strong>Your research:</strong> proposals with every saved
                revision, research works and their teams, the files you submit
                and every version of them, reviews and decisions, research
                areas, outputs and publication requests.
              </li>
              <li>
                <strong>Checks run on your work:</strong> similarity, compliance
                and AI assistance results.
              </li>
              <li>
                <strong>A record of actions:</strong> who did what and when,
                kept to protect the integrity of academic decisions.
              </li>
            </ul>
          ),
        },
        {
          id: "public",
          title: "What is public",
          body: (
            <p>
              Nothing you write is public unless the faculty approves it for
              public release. Then only the approved fields appear: title,
              public summary, research type, output type, faculty, department,
              the authors and research areas chosen in the request, and the full
              text if its rights allow, after any embargo. Drafts, reviews,
              decisions, files you did not release, and check results are never
              public. A published record can be withdrawn.
            </p>
          ),
        },
        {
          id: "sees",
          title: "Who sees your work",
          body: (
            <p>
              People see only what their role needs. A draft proposal is visible
              to you alone. Once submitted, your coordinator sees it; once your
              work starts, your research team, supervisor, examiner, department
              coordinator, faculty administrators and research administrators
              see it as their role allows. System administrators manage accounts
              and do not see research.
            </p>
          ),
        },
        {
          id: "checks",
          title: "Automated checks and AI",
          body: (
            <p>
              ResearchMAP compares work for similarity, checks submissions
              against faculty standards, and can suggest summaries and metadata.
              These results are advice for the people reviewing your work; they
              never approve, reject or grade anything. By default they run on
              the university's own servers, and your documents are not sent to
              outside services.
            </p>
          ),
        },
        {
          id: "agents",
          title: "AI agents you connect",
          body: (
            <p>
              If you connect your own AI agent, it works as you, and what it
              reads goes to the provider you chose, under that provider's terms.
              You choose the provider and are responsible for what your agent
              reads and does. You can disconnect it at any time.
            </p>
          ),
        },
        {
          id: "cookies",
          title: "Cookies",
          body: (
            <p>
              ResearchMAP uses one cookie, which keeps you signed in. It is
              needed for the service to work. Your appearance choice (System,
              Light or Dark) is kept in your browser. There are no advertising
              or tracking cookies.
            </p>
          ),
        },
        {
          id: "retention",
          title: "How long we keep it",
          body: (
            <p>
              Research records, submitted work, decisions and the record of
              actions are part of the university's academic record. They are
              kept under the university's retention schedule and are not deleted
              automatically. Removing them needs documented authority from the
              university. Withdrawing a public record is not deletion.
            </p>
          ),
        },
        {
          id: "rights",
          title: "Your rights",
          body: (
            <p>
              Under Cameroon's Law No. 2024/017 of 23 December 2024 on the
              protection of personal data, you can ask to see the personal data
              we hold about you, to correct it, and to object to or limit how it
              is used. To do so, <Ask email={operator.email} phone={null} />.
              When a correction affects the academic record, we keep the minimum
              attribution the record needs.
            </p>
          ),
        },
        {
          id: "changes",
          title: "Changes",
          body: (
            <p>When this notice changes, we update this page and its date.</p>
          ),
        },
      ]}
    />
  );
}

/** The terms of use (RM-116), approved on #130. */
export function TermsPage() {
  const operator = useOperator();
  return (
    <ReadingPage
      title="Terms of use"
      lead={`Last updated ${POLICIES_UPDATED}`}
      menu="Terms of use"
      sections={[
        {
          id: "about",
          title: "About these terms",
          body: (
            <p>
              ResearchMAP is run by {operator.name}. By using it you accept
              these terms and the university's rules on academic work and
              integrity.
            </p>
          ),
        },
        {
          id: "who",
          title: "Who can use ResearchMAP",
          body: (
            <p>
              Anyone may search and read published research. The workspace is
              for students and staff with a university account and the roles the
              university grants them.
            </p>
          ),
        },
        {
          id: "account",
          title: "Your account",
          body: (
            <ul>
              <li>
                Keep your password and sign-in codes to yourself; never share
                your account.
              </li>
              <li>
                What happens under your account, including through an AI agent
                you connect, is your responsibility.
              </li>
              <li>
                Tell the university at once if you think someone else has used
                your account.
              </li>
            </ul>
          ),
        },
        {
          id: "use",
          title: "Acceptable use",
          body: (
            <ul>
              <li>Submit only work you wrote or have the right to submit.</li>
              <li>
                Do not upload malware, or try to reach information your role
                does not give you.
              </li>
              <li>Keep other people's unpublished work confidential.</li>
              <li>
                Do not overload or disrupt the service, including with automated
                tools.
              </li>
            </ul>
          ),
        },
        {
          id: "work",
          title: "Your work",
          body: (
            <p>
              You keep the rights you hold in your work. By submitting it, you
              allow the university to store it, check it, and show it to the
              people whose roles involve your work. It becomes public only
              through an approved publication request, in which you confirm the
              rights for its release.
            </p>
          ),
        },
        {
          id: "advice",
          title: "Advice, not decisions",
          body: (
            <p>
              Similarity, compliance and AI results are advice. Every academic
              decision is made by a person in the right role.
            </p>
          ),
        },
        {
          id: "published",
          title: "Published research",
          body: (
            <p>
              You may read, quote and cite published research with its authors
              and record identifier. Any other reuse needs the rights holders'
              permission.
            </p>
          ),
        },
        {
          id: "availability",
          title: "Availability",
          body: (
            <p>
              The university works to keep ResearchMAP available and accurate,
              but it may be interrupted for maintenance or by faults.
            </p>
          ),
        },
        {
          id: "suspension",
          title: "Suspension",
          body: (
            <p>
              The university may suspend an account that breaks these terms or
              its rules.
            </p>
          ),
        },
        {
          id: "law",
          title: "Law and contact",
          body: (
            <p>
              These terms are governed by the laws of Cameroon. For questions,{" "}
              <Ask email={operator.email} phone={operator.phone} />.
            </p>
          ),
        },
      ]}
    />
  );
}
