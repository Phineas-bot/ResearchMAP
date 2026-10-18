import type { Guide } from "../features/public_portal/api";

/** A short user guide in the API's shape (RM-118), with the real guide's first ids. */
export const GUIDE: Guide = {
  version: "0123456789abcdef",
  title: "Using ResearchMAP",
  lead: "A guide for students, staff and visitors, with a section for each role.",
  sections: [
    {
      id: "search",
      title: "Search published research",
      markdown:
        "Anyone can read research the university has approved for public release, without an account.\n\n1. Type a title in the search box, then select **Search**.\n2. Open a result to read its summary.",
    },
    {
      id: "sign-in",
      title: "Sign in",
      markdown: "Students and staff sign in with their university email.",
    },
    {
      id: "supervisors",
      title: "Supervise and examine",
      markdown:
        "*For supervisors.*\n\n- Open **Supervision**.\n- Record a decision with a rationale.",
    },
    {
      id: "agents",
      title: "Use an AI agent (MCP)",
      markdown:
        "1. With Claude Code: `claude mcp add --transport http researchmap {mcp_endpoint}`\n\n> You are responsible for what your agent reads and does.",
    },
  ],
};
