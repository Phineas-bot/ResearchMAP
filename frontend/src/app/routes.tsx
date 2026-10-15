import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import { AgentActionPage } from "../features/agents/AgentActionPage";
import { ConnectAgentPage } from "../features/agents/ConnectAgentPage";
import { ConnectedAgentsPage } from "../features/agents/ConnectedAgentsPage";
import type { Me } from "../features/identity/api";
import { ChangePasswordPage } from "../features/identity/ChangePasswordPage";
import { NAVIGATION } from "../features/identity/navigation";
import { useSession } from "../features/identity/session";
import {
  ForgotPasswordPage,
  ResetPasswordPage,
} from "../features/identity/PasswordResetPages";
import { SignInPage } from "../features/identity/SignInPage";
import { UserAdministrationPage } from "../features/identity/UserAdministrationPage";
import {
  ProposalDetailPage,
  RevisionPage,
} from "../features/proposals/ProposalDetailPage";
import {
  EditProposalPage,
  NewProposalPage,
} from "../features/proposals/ProposalEditorPages";
import { ProposalListPage } from "../features/proposals/ProposalListPage";
import { SubmitProposalPage } from "../features/proposals/SubmitProposalPage";
import { ResearchPortfolioPage } from "../features/research_works/ResearchPortfolioPage";
import { ResearchWorkPage } from "../features/research_works/ResearchWorkPage";
import { ReviewProposalPage } from "../features/reviews/ReviewProposalPage";
import { ReviewQueuePage } from "../features/reviews/ReviewQueuePage";
import { ResearchReviewPage } from "../features/submission_reviews/ResearchReviewPage";
import { ResearchReviewQueuePage } from "../features/submission_reviews/ResearchReviewQueuePage";
import { DiscoverPage } from "../features/search/DiscoverPage";
import { Brand } from "../ui/Brand";
import { PageHeader } from "../ui/PageHeader";
import { EmptyState, ProblemNotice } from "../ui/States";
import { AppShell } from "./AppShell";
import { DashboardPage } from "./DashboardPage";
import { StandardsPage } from "../features/standards/StandardsPage";
import { CoveragePage } from "../features/coverage/CoveragePage";
import {
  PublicationQueuePage,
  PublicationRequestPage,
  PublicationReviewPage,
} from "../features/publication/PublicationPages";
import { CollaborationPage } from "../features/collaboration/CollaborationPage";
import { HomePage } from "../features/public_portal/HomePage";
import {
  DocsPage,
  PrivacyPage,
  TermsPage,
} from "../features/public_portal/ReadingPages";
import {
  PublicLayout,
  PublicRecordPage,
  PublicSearchPage,
} from "../features/public_portal/PublicPortalPages";
import {
  NewRequestPage,
  ReviseRequestPage,
} from "../features/collaboration/RequestPages";
import { NotificationsPage } from "../features/notifications/NotificationsPage";
import { AuditPage } from "../features/audit/AuditPage";
import { ImportBatchPage } from "../features/imports/ImportBatchPage";
import { ImportsPage } from "../features/imports/ImportsPage";
import { ReferenceDataPage } from "../features/reference_data/ReferenceDataPage";

function WorkspaceArea({ label }: { label: string }) {
  return (
    <div className="page">
      <PageHeader title={label} />
      <EmptyState icon="info" title="This area is not open yet">
        <p>
          It opens with an upcoming research workflow milestone. The server
          decides what your active role can see here.
        </p>
      </EmptyState>
    </div>
  );
}

function AuthenticatedApp({ me }: { me: Me }) {
  if (me.password_change_required) {
    return <ChangePasswordPage me={me} />;
  }
  return (
    <Routes>
      {/* RM-098: consent to an agent, on its own page like sign-in. */}
      <Route path="connect-agent" element={<ConnectAgentPage me={me} />} />
      <Route element={<AppShell me={me} />}>
        <Route path="workspace" element={<DashboardPage me={me} />} />
        <Route
          path="connected-agents"
          element={<ConnectedAgentsPage me={me} />}
        />
        <Route
          path="connected-agents/actions/:actionId"
          element={<AgentActionPage me={me} />}
        />
        <Route
          path="admin/users"
          element={<UserAdministrationPage me={me} />}
        />
        <Route path="proposals" element={<ProposalListPage />} />
        <Route path="proposals/new" element={<NewProposalPage me={me} />} />
        <Route
          path="proposals/:proposalId"
          element={<ProposalDetailPage me={me} />}
        />
        <Route
          path="proposals/:proposalId/edit"
          element={<EditProposalPage me={me} />}
        />
        <Route
          path="proposals/:proposalId/submit"
          element={<SubmitProposalPage me={me} />}
        />
        <Route path="review-queue" element={<ReviewQueuePage me={me} />} />
        <Route
          path="review-queue/:proposalId"
          element={<ReviewProposalPage me={me} />}
        />
        <Route path="research-reviews" element={<ResearchReviewQueuePage />} />
        <Route
          path="research-reviews/:reviewId"
          element={<ResearchReviewPage me={me} />}
        />
        <Route
          path="proposals/:proposalId/revisions/:revisionId"
          element={<RevisionPage />}
        />
        <Route path="research" element={<ResearchPortfolioPage me={me} />} />
        <Route path="standards" element={<StandardsPage me={me} />} />
        <Route path="discover" element={<DiscoverPage />} />
        <Route path="coverage" element={<CoveragePage me={me} />} />
        <Route path="collaboration" element={<CollaborationPage me={me} />} />
        <Route path="notifications" element={<NotificationsPage me={me} />} />
        <Route path="audit" element={<AuditPage me={me} />} />
        <Route path="imports" element={<ImportsPage me={me} />} />
        <Route path="imports/:batchId" element={<ImportBatchPage me={me} />} />
        <Route
          path="research-administration"
          element={<ReferenceDataPage me={me} />}
        />
        <Route path="collaboration/new" element={<NewRequestPage me={me} />} />
        <Route
          path="collaboration/requests/:requestId/revise"
          element={<ReviseRequestPage me={me} />}
        />
        <Route
          path="research-outputs/:outputId/publication-request"
          element={<PublicationRequestPage me={me} />}
        />
        <Route path="publication-requests" element={<PublicationQueuePage />} />
        <Route
          path="publication-requests/:requestId"
          element={<PublicationReviewPage me={me} />}
        />
        <Route
          path="research-works/:researchWorkId"
          element={<ResearchWorkPage me={me} />}
        />
        {NAVIGATION.filter(
          (item) =>
            ![
              "/workspace",
              "/admin/users",
              "/proposals",
              "/review-queue",
              "/research-reviews",
              "/research",
              "/standards",
              "/discover",
              "/coverage",
              "/publication-requests",
              "/collaboration",
              "/audit",
              "/imports",
              "/research-administration",
            ].includes(item.to),
        ).map((item) => (
          <Route
            key={item.to}
            path={item.to.slice(1)}
            element={<WorkspaceArea label={item.label} />}
          />
        ))}
        <Route path="*" element={<Navigate to="/workspace" replace />} />
      </Route>
    </Routes>
  );
}

function RequireSession() {
  const session = useSession();
  const location = useLocation();

  if (session.isPending) {
    return (
      <main className="session-state">
        <Brand />
        <p role="status" className="muted">
          Checking your session…
        </p>
      </main>
    );
  }
  if (session.isError) {
    return (
      <main className="session-state">
        <Brand />
        <ProblemNotice
          error={session.error}
          fallback="Your session could not be checked."
          onRetry={() => void session.refetch()}
        />
      </main>
    );
  }
  if (!session.data) {
    // The query and fragment come back too: an agent's consent link carries its
    // request in the fragment (RM-098).
    const from = location.pathname + location.search + location.hash;
    return <Navigate to="/sign-in" replace state={{ from }} />;
  }
  return <AuthenticatedApp me={session.data} />;
}

export function AppRoutes() {
  return (
    <Routes>
      {/* RM-097: the public homepage, for everyone, signed in or not. */}
      <Route path="/" element={<HomePage />} />
      <Route path="/sign-in" element={<SignInPage />} />
      {/* RM-104: self-service password reset, outside the session check. */}
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      {/* RM-071: anonymous public research, outside the session check. */}
      <Route path="/public" element={<PublicLayout />}>
        <Route index element={<Navigate to="research" replace />} />
        <Route path="research" element={<PublicSearchPage />} />
        <Route path="research/:identifier" element={<PublicRecordPage />} />
        <Route path="*" element={<Navigate to="research" replace />} />
      </Route>
      {/* RM-116: the user guide, privacy notice and terms, for everyone. */}
      <Route element={<PublicLayout />}>
        <Route path="/docs" element={<DocsPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/terms" element={<TermsPage />} />
      </Route>
      <Route path="/*" element={<RequireSession />} />
    </Routes>
  );
}
