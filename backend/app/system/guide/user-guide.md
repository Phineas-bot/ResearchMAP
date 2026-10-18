# Using ResearchMAP

A guide for students, staff and visitors, with a section for each role.

## Search published research {#search}

Anyone can read research the university has approved for public release, without an account.

1. Type a title, author, research area or department in the search box on the homepage, then select **Search**.
2. On **Browse research**, narrow the results by research area, faculty, department or research type.
3. Open a result to read its summary and details. Where the authors allow it, **Full text** opens the document. Some full texts open later, after an embargo date shown on the record.

## Sign in {#sign-in}

Students and staff sign in with their university email.

1. Select **Sign in**, choose **University email**, enter your address and select **Email me a code**.
2. Enter the code from the email. The first time, choose your department and whether you are a student or staff, then select **Create my account**.
3. If you hold more than one role, such as researcher and supervisor, switch between them from the role menu at the top of the workspace. What you see and can do depends on the role you are acting in.

Staff with a password account sign in with **Password**. If you forget it, use **Forgot password?** to get a reset link by email. Several wrong attempts lock the account for a while; a system administrator can unlock it.

## Propose research {#propose}

*For researchers: students and faculty.*

1. In the workspace, open **Proposals** and select **New proposal**.
2. Choose the research type (BSc project, Master's thesis or faculty research) and the semester, then write the title, abstract, keywords and methodology.
3. Save as often as you like: every save keeps a revision you can go back to. A draft is visible only to you.
4. On the proposal's **Evidence** tab you can run a related-work check, which compares your proposal with others you can open, and, when the university turns it on, **Find published literature**, which searches OpenAlex with your title and keywords. Both are advice only.
5. Select **Submit for review**. Your department coordinator approves the proposal, returns it for revision, or rejects it, and you are notified. A returned proposal can be edited and resubmitted; the coordinator's note says what should change.

Once your proposal is approved, your research work begins with its own page under **Research**.

## Carry out your research work {#submit}

*For researchers.*

1. Your research work's page shows each stage of its workflow, who acts next, and the deliverables you owe. Your coordinator assigns your supervisor; a Master's thesis also gets an examiner.
2. When a stage asks for a document, select its start action (for example **Start draft submission**), then upload the deliverable as a PDF. It is checked for malware first; you then submit that exact version. Submitted versions never change: a correction is a new version.
3. Your supervisor or examiner reviews the version and approves it or requests corrections. After corrections, you upload a new version and select **Submit corrections**. A final review by the faculty's Dean follows.
4. On your work you can also add co-researchers, propose research areas and technologies, check the metadata extracted from your documents, and see compliance results against your faculty's standards.
5. When your work is complete, add its outputs (thesis, dissertation, article, dataset, software and others) and select **Request publication** on an output. The faculty's Dean decides what becomes public, and when.

Similarity, compliance and AI results shown beside your work are advice for the people reviewing it. They never approve, reject or grade anything.

## Supervise and examine {#supervisors}

*For supervisors. Supervisors also examine; one person can be both the supervisor and the examiner of a work.*

1. Open **Supervision** to see the research reviews waiting for you: only works you are assigned to.
2. Open a review to read the exact submitted version, in the browser, with its evidence beside it: compliance against the faculty's standards, similarity with other work, and any AI assistance. Evidence is advice; your judgement decides.
3. Record a decision with a rationale: **Approve** moves the work on, **Request corrections** returns it to the researcher, and **Escalate** sends it to faculty governance.
4. Verify or reject the research areas your researchers propose for works you supervise. Technologies need no approval.
5. For a Master's thesis you examine, the same review page records your examiner decision.

## Coordinate a department {#coordinators}

*For department coordinators.*

1. **Review queue** lists the proposals submitted in your department. Open one and choose **Approve**, **Request revision** (say what should change) or **Reject** (say why). Approval creates the research work.
2. On a research work, use **Assign supervisor** and, for a Master's thesis, **Assign examiner**. Works missing a supervisor or examiner are flagged in **Research portfolio**.
3. For Master's theses, approve progression when the researcher requests a progress review.
4. **Research portfolio** shows every work in your department by research type, semester and stage. **Coverage** shows counts of your department's research, with small groups hidden.
5. In **Historical import**, approve or reject import batches for your department after checking their records.
6. You can validate the metadata extracted from your department's documents: accept, correct or reject each suggestion.

## Lead a faculty {#deans}

*For faculty administrators (Deans).*

1. **Research reviews** lists the final reviews in your faculty. Open one to read the exact final version with its evidence, then choose **Approve** to complete the work, or **Request corrections**, with a rationale.
2. **Publication requests** lists requests to publish outputs. Open one to see exactly what would become public: metadata, summary, authors, research areas, full text and any embargo. Choose **Approve** or **Reject** with a rationale. An approved record can later be removed from public view with **Withdraw publication**; a withdrawal is final.
3. **Standards** holds your faculty's compliance standards. Create a draft with **New standard**, add rules (page limits, required sections, reference counts and others), then select **Validate and freeze**. A standard applies from the date you schedule; earlier submissions keep the standard they were checked against.
4. **Research portfolio**, **Coverage** and **Historical import** work as for coordinators, across your whole faculty.

## Administer research {#research-administrators}

*For research administrators.*

1. **Reference data** holds the organization: faculties, departments, academic years and their semesters, research areas and technologies. Add or deactivate entries; deactivating keeps history. Proposals need a current or upcoming semester, so create each academic year's semesters ahead of time.
2. **Historical import** brings past research into ResearchMAP. Select **Stage a batch**, choose the department, and stage from a spreadsheet (a CSV template is provided) or a JSON manifest, with one PDF per record. Select **Validate batch**, wait for the coordinator's or Dean's approval, then **Commit batch**.
3. **Research portfolio** shows completed and archived work across the institution. Completed works can be archived.
4. **Coverage** shows institution-wide counts, with small groups hidden.
5. **Audit** lets you search the audit history of research activity by action, actor role and actor name. Account records are for system administrators.

## Administer accounts {#system-administrators}

*For system administrators.*

1. **User administration** lists every account. Select **Create user** to add one with a temporary password, which the person changes at first sign-in.
2. Open an account to add or end roles. Department roles (researcher, supervisor, coordinator) need a department; the Dean's role needs a faculty.
3. From the same page you can **Reset password**, unlock an account after too many failed sign-ins, and **Deactivate** or reactivate it. Deactivating ends the person's sessions and connected agents.
4. **Audit** lets you search account and role changes. Research records are for research administrators.

System administrators see no research: their role is accounts and access only.

## Understand advisory evidence {#evidence}

ResearchMAP shows several kinds of automated evidence. All of it is advice for people; none of it approves, rejects, grades or accuses.

- **Related-work check:** compares a proposal with others the reader can open, and shows the closest ones with the shared terms.
- **Similarity:** compares a submitted version with other projects, marking verbatim overlap, paraphrase and related topics, with both passages side by side.
- **Compliance:** checks a submitted version against the faculty's standard, rule by rule. Rules that depend on extracted structure say so.
- **AI assistance:** when the university turns it on, summaries and suggestions that cite the passages they come from. Statements without a source are marked unsupported.

An advisory panel says which revision it ran on, and warns when the work has changed since.

## Use an AI agent (MCP) {#agents}

When the university turns it on, you can connect an AI agent you choose, such as Claude, to work in ResearchMAP as you.

1. Add ResearchMAP to your agent as a remote MCP server at `{mcp_endpoint}`. With Claude Code: `claude mcp add --transport http researchmap {mcp_endpoint}`
2. Your browser opens ResearchMAP's consent screen. Sign in if asked, choose the role your agent acts in, choose **Read and write** or **Read only**, and select **Allow**.
3. Ask your agent to read your proposals, prepare a draft, or summarise feedback. Decisions it prepares (approvals, reviews, publication and similar) wait for you to confirm them in ResearchMAP.
4. See and disconnect your agents under **Connected agents** in the account menu.

> Your agent can do anything your role can do. Decisions it prepares run only after you confirm each one here. What your agent reads leaves ResearchMAP and goes to the provider you chose, including other people's work your role can see. You are responsible for what your agent reads and does.
