# ResearchWork lifecycle

ResearchProposal approval creates or links a `ResearchWork` and assigns a versioned `WorkflowTemplate`. Workflow instances record the current stage while `TransitionHistory` preserves actor, decision, comments and timestamp.

A reference lifecycle is proposal draft/review → active research → governed submissions → quality/integrity evidence → human review/corrections → final approval → archive → optional publication request. BSc, Master's and faculty research may use different simple templates.

Corrections create a new immutable `SubmissionVersion`. Submission readiness, compliance, similarity, AI analysis, academic review, output, recognition, collaboration, graph/vector readiness, archive and publication each retain their own status; they must not be compressed into one ambiguous ResearchWork status.
