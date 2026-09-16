# Domain model map

Core concepts include User, ResearcherProfile, Faculty, Department, ResearchProposal, ResearchWork, ResearchParticipant, SupervisionAssignment, WorkflowTemplate/Instance, ResearchOutput, Submission, immutable SubmissionVersion, StandardProfile, ComplianceReport, SimilarityReport, AIAnalysisReport, AcademicReview, PublicationRecord, ResearchArea, Technology, RepositoryLink, ResearchRelationship, Recognition, CollaborationRequest, Notification and AuditEvent.

`ResearchWork` is the central aggregate across BSc, Master's and faculty research. Evidence-heavy reports, reviews and publication remain separate aggregates with independent histories. The domain/data baseline owns attributes, cardinalities, invariants and lifecycle rules; ORM classes must not become the domain specification.
