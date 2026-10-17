import "./design/fonts";
import "./design/fonts.css";
import "./design/tokens.css";
import "./design/base.css";
import "./ui/ui.css";
import "./app/shell.css";
import "./features/identity/identity.css";
import "./features/proposals/proposals.css";
import "./features/reviews/reviews.css";
import "./features/evidence/evidence.css";
import "./features/literature/literature.css";
import "./features/help/help.css";
import "./features/research_works/research_works.css";
import "./features/submissions/submissions.css";
import "./features/metadata_validation/metadata.css";
import "./features/integrations/integrations.css";
import "./features/standards/standards.css";
import "./features/ai_assistance/ai_assistance.css";
import "./features/compliance/compliance.css";
import "./features/imports/imports.css";
import "./features/reference_data/reference_data.css";
import "./features/submission_reviews/submission_reviews.css";
import "./features/thesis_questions/thesis_questions.css";
import "./features/similarity/similarity.css";
import "./features/search/search.css";
import "./features/coverage/coverage.css";
import "./features/publication/publication.css";
import "./features/collaboration/collaboration.css";
import "./features/notifications/notifications.css";
import "./features/audit/audit.css";
import "./features/agents/agents.css";
import "./features/public_portal/public_portal.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import { AppRoutes } from "./app/routes";
import { startAppearance } from "./design/appearance";
import { institutionFromEnv } from "./design/institution";
import { InstitutionProvider } from "./design/InstitutionProvider";

const queryClient = new QueryClient();
startAppearance();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <InstitutionProvider value={institutionFromEnv(import.meta.env)}>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </QueryClientProvider>
    </InstitutionProvider>
  </StrictMode>,
);
