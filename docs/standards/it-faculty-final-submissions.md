# IT faculty standards for final submissions (RM-108)

The machine-readable definition is [it-faculty-final-submissions.json](it-faculty-final-submissions.json). The [loader](../../tools/load_standards.py) puts it in force through the API as the faculty's dean.

**Scope** (owner decisions, 2026-10-09):
- The Faculty of Information Technology (`IT`) only; Business and Management standards come later.
- Final submissions only. There is no standard for drafts.
- No minimum reference count. Guide items that can't be checked automatically are left to supervisors.

**Source.** *The Complete Thesis Writing Guide — CS / IT / ICT* (ICT University). The values below are the guide's own; where the guide states more than one value, the most specific rule for the degree is used, and the choice is noted.

## Limits

Below the minimum fails as an **error**; above the maximum fails as a **warning** ([range semantics](../api/standards-and-compliance.md#rule-types-rm-107)).

| | BSc final report (`BSC_PROJECT` / `FINAL_REPORT`) | Master's thesis (`MASTERS_THESIS` / `MASTER_THESIS`) | Faculty research output (`FACULTY_RESEARCH` / `RESEARCH_OUTPUT`) |
| --- | --- | --- | --- |
| PDF pages | 40–80 | at least 60, no maximum | 4–12 |
| Abstract words | 150–250 | 250–300 | 150–250 |
| Keywords | 5–7 | 5–7 | 4–6 |
| Main-text words | 8,000–15,000 | 15,000–40,000 | not checked |

Where each value comes from:
- **Pages:** Table 1.1 gives Bachelor's thesis / FYP 40–80 pages, Master's 60–120+ and research article 4–12. "120+" allows longer, so a Master's thesis has no maximum.
- **Abstract:** Part III §7 gives 150–250 words for a Bachelor's thesis and 250–300 for a Master's. Part V gives 150–250 for a research article. The guide's broader ranges (100–300 for an FYP report in Part VIII, 150–300 in Table 18.3) aren't used.
- **Keywords:** Part III §8 and the Part XII checklist give 5–7. Part V gives 4–6 for an article.
- **Main text:** Table 18.2 gives Bachelor's 8,000–15,000 and Master's 15,000–40,000, excluding preliminary pages, references and appendices. The engine counts from the Introduction or Chapter 1 heading to the References heading. The guide gives no word range for an article.

## Required sections

Headings match tolerantly: case, "Chapter 2", numbering and punctuation are ignored, and a label before a colon counts ("Keywords: …").

**Both theses** follow the five-chapter structure of Part IV (thesis titles) and Part VIII (FYP titles). The other titles listed are those two naming schemes plus the guide's own synonyms.

| Severity | Section | Also accepted |
| --- | --- | --- |
| Error | Abstract | — |
| Error | Keywords | Key words, Index Terms |
| Error | Chapter 1: General Introduction | Introduction |
| Error | Chapter 2: Literature Review | Literature Review and Theoretical Study, Review of Literature, Related Work |
| Error | Chapter 3: Methodology | Research Methodology; Research Methodology, Tools, and System Design; Research Methodology and System Design; Methodology and Design |
| Error | Chapter 4: Implementation and System Evaluation | Implementation and Evaluation, Implementation, Implementation and Results, Results, Results and Discussion |
| Error | Chapter 5: Conclusion and Perspectives | Conclusion, Conclusions, General Conclusion, Conclusion and Recommendations |
| Error | References | Bibliography, Reference List, References (Bibliography) |
| Warning | List of Figures | — |
| Warning | List of Tables | — |
| Warning | List of Acronyms | List of Abbreviations, List of Acronyms and Abbreviations, Abbreviations, Acronyms |
| Warning | Acknowledgements | Acknowledgments, Acknowledgement, Acknowledgment |

**Faculty research output** follows the research-article (IMRaD) structure of Part V, so it has no chapters and no preliminary lists:

| Severity | Section | Also accepted |
| --- | --- | --- |
| Error | Abstract, Keywords, References | as above |
| Error | Introduction | — |
| Error | Related Work | Literature Review |
| Error | Methods | Materials and Methods, Methodology, Method |
| Error | Results | Results and Discussion |
| Error | Discussion | Results and Discussion |
| Error | Conclusion | Conclusions, Conclusion and Future Work |

## Putting it in force

The faculty's dean runs the loader against a running ResearchMAP. It signs in, acts in their Faculty Administrator role for `IT`, and for each standard creates a draft, validates it and activates it a few minutes from now. Every step goes through the API, so each is authorised and audited as the dean. Running it again changes nothing; a changed definition becomes the next version of that standard.

```
RESEARCHMAP_STANDARDS_PASSWORD=… python tools/load_standards.py \
  docs/standards/it-faculty-final-submissions.json \
  --base-url http://localhost:3400 --email <the IT dean's email>
```

To change a value, edit the JSON (and this table), then run the loader again.
