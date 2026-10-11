import type { ReactNode } from "react";

import { Badge } from "../../ui/Badge";
import { Disclosure } from "../../ui/Disclosure";
import { SimilarityBar } from "../../ui/SimilarityBar";
import type { BadgeTone } from "../../ui/status";
import { RESEARCH_TYPE_LABELS, type ResearchType } from "../proposals/api";
import type {
  PieceLocation,
  SimilarityLabel,
  SimilarityPair,
  SimilarityReport,
  SimilaritySource,
} from "./api";

/**
 * RM-106 (ADR-018): a paraphrase similarity report, as approved on #111. Labels come from
 * evaluated thresholds; every number is computed from the sources this viewer may see.
 */
const LABELS: Record<SimilarityLabel, { text: string; tone: BadgeTone }> = {
  verbatim: { text: "Verbatim", tone: "attention" },
  paraphrase: { text: "Paraphrase", tone: "warning" },
  related_topic: { text: "Related topic", tone: "neutral" },
};

const LANGUAGES: Record<string, string> = { en: "English", fr: "French" };
const WORD = /(\p{L}[\p{L}\p{N}'’-]*|\p{N}+)/u;

function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function words(text: string): Set<string> {
  return new Set(
    text
      .split(WORD)
      .filter((part) => WORD.test(part))
      .map((part) => part.toLocaleLowerCase()),
  );
}

/** The text with the words it shares with the other passage marked. */
function marked(text: string, other: string): ReactNode[] {
  const shared = words(other);
  return text
    .split(WORD)
    .map((part, index) =>
      WORD.test(part) && shared.has(part.toLocaleLowerCase()) ? (
        <mark key={index}>{part}</mark>
      ) : (
        part
      ),
    );
}

function where(location: PieceLocation): string {
  return location.page_number === null
    ? `characters ${location.start_offset}–${location.end_offset}`
    : `page ${location.page_number}`;
}

function fileLink(url: string, location: PieceLocation): string {
  return location.page_number === null
    ? url
    : `${url}#page=${location.page_number}`;
}

function PairScore({ pair }: { pair: SimilarityPair }) {
  const [name, value] =
    pair.label === "verbatim"
      ? ["Shared wording", pair.word_overlap]
      : pair.label === "paraphrase"
        ? ["Confirmed", pair.confirmation_score ?? 0]
        : ["Meaning", pair.cosine];
  return (
    <span className="pair__score">
      <span className="pair__score-name">{name}</span>
      <SimilarityBar value={value} />
    </span>
  );
}

function Explanation({ pair }: { pair: SimilarityPair }) {
  const explanation = pair.explanation;
  if (explanation === null) return null;
  if (explanation.status === "UNAVAILABLE" || explanation.text === null) {
    return (
      <p className="muted pair__unexplained">
        An AI explanation couldn't be produced.
      </p>
    );
  }
  return (
    <section
      className="pair__explanation"
      aria-label={`AI explanation of pair ${pair.ordinal}`}
    >
      <span className="advisory__label">AI explanation</span>
      <p>{explanation.text}</p>
      <small>
        {explanation.model ?? explanation.provider} · cites both passages · from
        a language model: check it against both passages.
      </small>
    </section>
  );
}

function Pair({ pair }: { pair: SimilarityPair }) {
  const label = LABELS[pair.label];
  const translated = pair.target_language !== pair.source_language;
  const highlight = pair.label === "verbatim";
  return (
    <li className="pair">
      <div className="pair__head">
        <Badge tone={label.tone}>{label.text}</Badge>
        {translated && pair.source_language in LANGUAGES ? (
          <span className="chip">
            Translated · {LANGUAGES[pair.source_language]} source
          </span>
        ) : null}
        <PairScore pair={pair} />
      </div>
      <div className="pair__spans">
        <section aria-label={`This submission, pair ${pair.ordinal}`}>
          <div className="pair__where">
            This submission · {where(pair.target_location)}
          </div>
          <blockquote>
            {highlight
              ? marked(pair.target_text, pair.source_text)
              : pair.target_text}
          </blockquote>
          <a href={fileLink(pair.target_file_url, pair.target_location)}>
            Open in the file
          </a>
        </section>
        <section aria-label={`Source, pair ${pair.ordinal}`}>
          <div className="pair__where">
            Source · {where(pair.source_location)}
          </div>
          <blockquote>
            {highlight
              ? marked(pair.source_text, pair.target_text)
              : pair.source_text}
          </blockquote>
          <a href={fileLink(pair.source_file_url, pair.source_location)}>
            Open in the file
          </a>
        </section>
      </div>
      <Explanation pair={pair} />
    </li>
  );
}

function Source({ source, open }: { source: SimilaritySource; open: boolean }) {
  const label = LABELS[source.strongest_label];
  const type = RESEARCH_TYPE_LABELS[source.research_type as ResearchType];
  return (
    <li className="source">
      <details open={open}>
        <summary>
          <span className="source__title">{source.title}</span>
          <span className="source__side">
            <Badge tone={label.tone}>{label.text}</Badge>
          </span>
          <span className="source__meta">
            <span>
              {source.strongest_label === "related_topic"
                ? "Not counted in coverage"
                : `Covers ${percent(source.coverage)} of the compared text`}
            </span>
            <span>
              {source.pair_count === source.pairs.length
                ? `${source.pair_count} ${source.pair_count === 1 ? "pair" : "pairs"}`
                : `${source.pair_count} pairs, ${source.pairs.length} shown`}
            </span>
            {type ? <span>{type}</span> : null}
            {source.same_research_work ? (
              <span className="chip">This research work</span>
            ) : null}
          </span>
        </summary>
        <ol className="pairs" aria-label={`Pairs with ${source.title}`}>
          {source.pairs.map((pair) => (
            <Pair key={pair.ordinal} pair={pair} />
          ))}
        </ol>
      </details>
    </li>
  );
}

function thresholds(configuration: Record<string, unknown>): string | null {
  const values = configuration.thresholds as Record<string, number> | undefined;
  if (!values) return null;
  const fixed = (value: number) => value.toFixed(2);
  return (
    `Verbatim: shared wording ≥ ${fixed(values.verbatim_overlap)}. ` +
    `Paraphrase: confirmed ≥ ${fixed(values.paraphrase_score)} and the source passage ` +
    `implies this submission's ≥ ${fixed(values.entailment_score)} (one direction: a ` +
    `paraphrase may leave out details of its source). ` +
    `Related topic: meaning ≥ ${fixed(values.related_cosine)}.`
  );
}

export function ParaphraseReport({ report }: { report: SimilarityReport }) {
  const sources = report.sources ?? [];
  const coverage = report.coverage ?? 0;
  const byLabel = report.coverage_by_label ?? { verbatim: 0, paraphrase: 0 };
  const compared = report.stage_timings?.target_pieces;
  const rule = thresholds(report.configuration);
  return (
    <>
      {sources.length === 0 ? (
        <p className="muted">
          Nothing matched other projects you can see. Sources you can't see
          don't appear here and aren't counted.
        </p>
      ) : (
        <>
          <div className="coverage">
            <div className="coverage__figure">
              <span className="coverage__value num">{percent(coverage)}</span>
              <span className="coverage__caption">
                of the compared text matches other projects you can see
              </span>
            </div>
            <div
              className="coverage__bar"
              role="img"
              aria-label={`${percent(byLabel.verbatim)} verbatim, ${percent(byLabel.paraphrase)} paraphrase`}
            >
              <span
                className="coverage__verbatim"
                style={{ width: percent(byLabel.verbatim) }}
              />
              <span
                className="coverage__paraphrase"
                style={{ width: percent(byLabel.paraphrase) }}
              />
            </div>
            <div className="coverage__legend">
              <span>
                <i className="coverage__verbatim" />
                Verbatim{" "}
                <span className="num">{percent(byLabel.verbatim)}</span>
              </span>
              <span>
                <i className="coverage__paraphrase" />
                Paraphrase{" "}
                <span className="num">{percent(byLabel.paraphrase)}</span>
              </span>
              <span>
                {compared === undefined
                  ? ""
                  : `${compared} passages compared · `}
                {sources.length} source{" "}
                {sources.length === 1 ? "project" : "projects"}
              </span>
            </div>
          </div>
          <ul className="sources" aria-label="Source projects">
            {sources.map((source, index) => (
              <Source
                key={source.research_work_id}
                source={source}
                open={index === 0}
              />
            ))}
          </ul>
        </>
      )}
      <Disclosure
        summary="About this analysis"
        className="similarity-provenance"
      >
        <dl className="facts">
          <dt>Compared with</dt>
          <dd>
            Submitted versions in this faculty, excluding this document's other
            versions
          </dd>
          <dt>Excluded</dt>
          <dd>
            Front matter, contents, headings, captions, references, and wording
            shared by many documents, such as declarations and templates
          </dd>
          <dt>Models</dt>
          <dd>
            BGE-M3 finds candidates, the BGE reranker confirms them, and a
            multilingual entailment model checks that the source passage
            supports what this submission's passage says. All run on
            ResearchMAP's own servers.
          </dd>
          {rule ? (
            <>
              <dt>Labels</dt>
              <dd>{rule}</dd>
            </>
          ) : null}
          <dt>Algorithm</dt>
          <dd>
            <span className="mono">{report.algorithm_version}</span>
            {report.runtime_ms === null
              ? null
              : ` · ${Math.round(report.runtime_ms / 1000)} s`}
          </dd>
        </dl>
      </Disclosure>
    </>
  );
}
