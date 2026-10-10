import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { EmptyState, ProblemNotice, Skeleton } from "../../ui/States";
import type { BadgeTone } from "../../ui/status";
import { ExactTime, When } from "../../ui/When";
import { expectedText, RULE_TYPES, SEVERITY } from "../compliance/labels";
import type { Me } from "../identity/api";
import { ActivationForm } from "./ActivationForm";
import {
  createNextVersion,
  getStandards,
  type Rule,
  standardKeys,
  type StandardVersion,
  validateStandard,
} from "./api";
import { RESEARCH_TYPES } from "./labels";
import { StandardForm } from "./StandardForm";

type Standing = { label: string; tone: BadgeTone };

/** Where each version stands: draft, validated, scheduled, in force or replaced. */
function standings(
  versions: readonly StandardVersion[],
  now: number,
): Map<string, Standing> {
  const started = versions.filter(
    (item) =>
      item.activation &&
      new Date(item.activation.effective_at).getTime() <= now,
  );
  const current = started.reduce<StandardVersion | null>(
    (latest, item) =>
      latest === null ||
      item.activation!.effective_at > latest.activation!.effective_at
        ? item
        : latest,
    null,
  );
  return new Map(
    versions.map((item) => [
      item.id,
      item.status === "DRAFT"
        ? { label: "Draft", tone: "neutral" }
        : item.activation === null
          ? { label: "Validated", tone: "info" }
          : item.id === current?.id
            ? { label: "In force", tone: "success" }
            : new Date(item.activation.effective_at).getTime() > now
              ? { label: "Scheduled", tone: "attention" }
              : { label: "Replaced", tone: "neutral" },
    ]),
  );
}

function parameter(rule: Rule): Record<string, unknown> {
  switch (rule.type) {
    case "REQUIRED_SECTION":
      return {
        section_title: rule.section_title,
        alternatives: rule.alternatives,
      };
    case "MIN_REFERENCE_COUNT":
      return { minimum: rule.minimum };
    case "MAX_PDF_PAGE_COUNT":
      return { maximum: rule.maximum };
    default:
      return { minimum: rule.minimum, maximum: rule.maximum };
  }
}

/** A range's severity follows from the limit crossed (RM-107). */
function severityText(rule: Rule): string {
  return "severity" in rule
    ? SEVERITY[rule.severity]
    : "Error below the minimum, warning above the maximum";
}

function RuleList({ rules }: { rules: readonly Rule[] }) {
  return (
    <ol className="standard-rule-list">
      {rules.map((rule) => (
        <li key={rule.id}>
          <strong>{rule.title}</strong>
          <span className="muted">
            {RULE_TYPES[rule.type]}: {expectedText(rule.type, parameter(rule))}{" "}
            · {severityText(rule)}
          </span>
        </li>
      ))}
    </ol>
  );
}

function VersionItem({
  me,
  facultyId,
  item,
  standing,
  latest,
}: {
  me: Me;
  facultyId: string;
  item: StandardVersion;
  standing: Standing;
  latest: boolean;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<
    "edit" | "confirm-validate" | "activate" | null
  >(null);
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: standardKeys.list(facultyId) });
  const validate = useMutation({
    mutationFn: () => validateStandard(me.csrf_token, item.id),
    onSuccess: () => {
      setOpen(null);
      void refresh();
    },
  });
  const next = useMutation({
    mutationFn: () => createNextVersion(me.csrf_token, item.profile_id),
    onSuccess: () => void refresh(),
  });

  return (
    <li className="standard-version">
      <span className="standard-version__line">
        <strong>Version {item.version}</strong>
        <Badge tone={standing.tone}>{standing.label}</Badge>
      </span>
      {item.activation ? (
        <span className="trail__meta">
          Applies from <ExactTime value={item.activation.effective_at} /> ·
          Activated <When value={item.activation.activated_at} /> · “
          {item.activation.rationale}”
        </span>
      ) : item.validated_at ? (
        <span className="trail__meta">
          Validated <When value={item.validated_at} />. It can no longer change.
        </span>
      ) : (
        <span className="trail__meta">
          Last edited <When value={item.updated_at} />
        </span>
      )}
      {open === "edit" ? (
        <StandardForm
          me={me}
          facultyId={facultyId}
          draft={{ id: item.id, rules: item.rules }}
          onDone={() => setOpen(null)}
        />
      ) : (
        <RuleList rules={item.rules} />
      )}
      {open === "confirm-validate" ? (
        <div
          className="standard-version__confirm"
          role="group"
          aria-label="Confirm validation"
        >
          <p>
            Validating freezes version {item.version} permanently. You can then
            activate it, and change it only by starting a new version.
          </p>
          <div className="form-actions">
            <Button variant="secondary" onClick={() => setOpen(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={validate.isPending}
              onClick={() => validate.mutate()}
            >
              {validate.isPending ? "Validating…" : "Validate and freeze"}
            </Button>
          </div>
        </div>
      ) : null}
      {open === "activate" ? (
        <ActivationForm
          me={me}
          facultyId={facultyId}
          versionId={item.id}
          onDone={() => setOpen(null)}
        />
      ) : null}
      {open === null ? (
        <div className="standard-version__actions">
          {item.status === "DRAFT" ? (
            <>
              <Button size="sm" onClick={() => setOpen("edit")}>
                Edit rules
              </Button>
              <Button size="sm" onClick={() => setOpen("confirm-validate")}>
                Validate
              </Button>
            </>
          ) : null}
          {item.status === "VALIDATED" && item.activation === null ? (
            <Button size="sm" onClick={() => setOpen("activate")}>
              Activate
            </Button>
          ) : null}
          {latest && item.status === "VALIDATED" ? (
            <Button
              size="sm"
              variant="ghost"
              disabled={next.isPending}
              onClick={() => next.mutate()}
            >
              Start version {item.version + 1}
            </Button>
          ) : null}
        </div>
      ) : null}
      <ProblemNotice
        error={validate.error ?? next.error}
        fallback="That change couldn't be made. Nothing was changed."
      />
    </li>
  );
}

function ProfileBlock({
  me,
  facultyId,
  versions,
}: {
  me: Me;
  facultyId: string;
  versions: readonly StandardVersion[];
}) {
  const titleId = useId();
  const [{ scope }] = versions;
  const [now] = useState(() => Date.now());
  const standing = standings(versions, now);
  const latest = Math.max(...versions.map((item) => item.version));
  return (
    <section className="panel" aria-labelledby={titleId}>
      <div className="panel__head">
        <h2 id={titleId} className="panel__title">
          {RESEARCH_TYPES[scope.research_type]} ·{" "}
          <span className="mono">{scope.submission_requirement_code}</span>
        </h2>
      </div>
      <ol className="panel__body standard-versions">
        {versions.map((item) => (
          <VersionItem
            key={item.id}
            me={me}
            facultyId={facultyId}
            item={item}
            standing={standing.get(item.id)!}
            latest={item.version === latest}
          />
        ))}
      </ol>
    </section>
  );
}

/** Versions arrive grouped by scope, newest first; keep that order. */
function byProfile(items: readonly StandardVersion[]): StandardVersion[][] {
  const groups = new Map<string, StandardVersion[]>();
  for (const item of items) {
    groups.set(item.profile_id, [...(groups.get(item.profile_id) ?? []), item]);
  }
  return [...groups.values()];
}

/**
 * The faculty's versioned standards. A Faculty Administrator drafts, validates and
 * activates them; compliance checks select the version in force at the right time.
 */
export function StandardsPage({ me }: { me: Me }) {
  const facultyId = me.active_role?.scope.faculty?.id;
  const [creating, setCreating] = useState(false);
  const standards = useQuery({
    queryKey: standardKeys.list(facultyId ?? ""),
    queryFn: ({ signal }) => getStandards(facultyId!, signal),
    enabled: Boolean(facultyId),
  });

  if (!facultyId) {
    return (
      <div className="page">
        <PageHeader title="Faculty standards" />
        <EmptyState title="Standards belong to a faculty">
          <p>Switch to your Faculty Administrator role to manage them.</p>
        </EmptyState>
      </div>
    );
  }

  return (
    <div className="page standards-page">
      <PageHeader
        title="Faculty standards"
        description="Checks for one research type and submission requirement. Validating a version freezes it, and activating it applies it from a time you choose."
        actions={
          creating ? null : (
            <Button variant="primary" onClick={() => setCreating(true)}>
              New standard
            </Button>
          )
        }
      />
      {creating ? (
        <section className="panel" aria-labelledby="new-standard-title">
          <div className="panel__head">
            <h2 id="new-standard-title" className="panel__title">
              New standard
            </h2>
          </div>
          <div className="panel__body">
            <StandardForm
              me={me}
              facultyId={facultyId}
              onDone={() => setCreating(false)}
            />
          </div>
        </section>
      ) : null}
      {standards.isPending ? (
        <Skeleton label="Loading faculty standards…" rows={3} />
      ) : standards.isError ? (
        <ProblemNotice
          error={standards.error}
          title="The standards couldn't be loaded"
          fallback="Nothing was changed. Try again in a moment."
          onRetry={() => void standards.refetch()}
        />
      ) : standards.data.items.length === 0 ? (
        creating ? null : (
          <EmptyState title="No standards yet">
            <p>
              Create a standard for a research type and submission requirement.
              Submitted versions are checked against it once it is active.
            </p>
          </EmptyState>
        )
      ) : (
        byProfile(standards.data.items).map((versions) => (
          <ProfileBlock
            key={versions[0].profile_id}
            me={me}
            facultyId={facultyId}
            versions={versions}
          />
        ))
      )}
    </div>
  );
}
