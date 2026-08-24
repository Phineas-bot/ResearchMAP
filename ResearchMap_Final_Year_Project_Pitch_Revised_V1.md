**RESEARCHMAP**

An Intelligent ICT University Research Knowledge and Collaboration Platform

**Proposed BSc Computer Science Final Year Project**

**CORE IDEA: Turn student projects from scattered, short-lived records into a living institutional research memory that future cohorts can discover, extend, collaborate on and improve.**

# **1\. The Problem and Opportunity**

Universities produce valuable student research every year, but much of it becomes fragmented across reports, personal repositories, departmental files and individual supervisors. As a result:

- Students often propose projects that are highly similar to work already completed in previous years.
- Good projects frequently end at graduation instead of being extended by future students.
- Students struggle to discover related work, reusable code, research gaps and appropriate lecturers/supervisors.
- The university lacks a clear longitudinal view of its student innovation, strongest projects, research trends and supervision expertise.

# **2\. Proposed Solution**

ResearchMap will build a **semantic, connected knowledge base of student research**. It will organize projects, reports, research areas, technologies, lecturers, supervision histories, repositories and outcomes, then connect related work through semantic search and a research knowledge graph.

| **FOR STUDENTS**<br><br>Discover similar projects, compare details, identify extensions, find relevant lecturers, access reports/repositories, and collaborate or continue previous work. | **FOR THE UNIVERSITY**<br><br>Track project evolution, identify duplication, map research lineages, understand lecturer expertise, highlight notable work, and monitor innovation trends across academic years. |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |

# **3\. Core Capabilities**

- **Semantic project discovery —** find related work even when titles use different wording.
- **Similarity & duplication intelligence —** flag highly similar proposals and show evidence rather than automatically rejecting them.
- **Research lineage mapping —** connect projects through relationships such as similar to, extends, derived from, uses technology and supervised by.
- **Lecturer/supervisor matching —** recommend relevant lecturers using actual supervision history, research areas and previous project outcomes; final allocation remains a university decision.
- **Continuation & collaboration —** link repositories and indicate projects that are open for extension, maintenance or collaboration.
- **Institutional research analytics —** track top/notable projects, emerging or neglected research areas, technologies, supervision patterns and innovation trends over time.

# **4\. Example Research Lifecycle**

| **New idea** | **Discover <br>past work** | **Check <br>similarity** | **Extend / <br>differentiate** | **Develop & <br>collaborate** | **Publish & <br>connect** | **Future cohort <br>builds on it** |
| ------------ | -------------------------- | ------------------------ | ------------------------------ | ----------------------------- | ------------------------- | ---------------------------------- |

The aim is to change the culture from **"avoid duplication"** to **"build on what the university already knows."**

# **5\. BSc Scope and Feasibility**

The first BSc V1 implementation will remain focused on one department and a manageable collection of historical projects, while still delivering the complete approved V1 feature set:

- Project/PDF ingestion and structured metadata extraction.
- Semantic search and similarity scoring for existing projects and new proposals.
- Interactive knowledge graph showing projects, research areas, technologies and lecturers.
- Lecturer/research-area discovery and evidence-based matching.
- Project history, research-lineage and repository/collaboration links.
- Basic analytics across academic years, including notable projects and research trends, plus role-aware in-app workflow notifications.

| **BACKEND**<br><br>Python / FastAPI | **FRONTEND**<br><br>React | **KNOWLEDGE GRAPH**<br><br>Neo4j Community | **SEMANTIC SEARCH**<br><br>SentenceTransformers + pgvector |
| ----------------------------------- | ------------------------- | ------------------------------------------ | ---------------------------------------------------------- |

Supporting tools: PyMuPDF/Tesseract for document extraction; PostgreSQL + pgvector for metadata. The proposed stack is open-source and can be developed locally without paid AI APIs or specialized hardware.

# **6\. Main Research Question**

**Can a semantic knowledge-graph-based platform improve the discovery, continuity, originality, reuse and supervision matching of student research compared with conventional university project repositories and keyword-based search?**

# **7\. Expected Value to ICT University**

- **Preserve institutional knowledge —** student research remains discoverable and useful after graduation.
- **Encourage continual innovation —** new cohorts can extend, improve or deliberately differentiate previous work.
- **Support better project decisions —** students, lecturers and administrators gain evidence about similarity, expertise and prior outcomes.
- **Build a measurable innovation history —** the university can track its strongest projects, research clusters and evolution over many years.

**LONG-TERM VISION: ResearchMap becomes ICT University's institutional memory for student innovation—where every completed project strengthens the knowledge available to the next cohort.**

**V1 scope revision:** The approved BSc V1 now includes Project Recognition, Research Coverage Explorer, GitHub metadata integration, Collaboration Requests, Automatic Metadata Extraction, mandatory Neo4j, Docker/Docker Compose, and an in-app Notification Engine.