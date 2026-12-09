# AI use and attribution

This report discloses how generative AI was used to produce the contents of this repository, following the
course's
[AI attribution guidance](https://github.com/langd0n-classes/course-commons/blob/main/learning-architecture/ai-attribution-guidance.md)
and the [AI Attribution levels](https://langd0n.com/ai-attribution/).

**Tool:** Claude Code (Anthropic), a coding assistant that reads and edits files in the repository and runs
commands on the developer's computer. It was used from October to December 2026.

**Data and privacy:** the assistant ran on the developer's computer and could read files there, including the
outputs of test runs on the live report data (for example, the count-only history import report). Sign-in
files, client secrets and contact details were never committed to the repository or shared: they are gitignored,
and every export drops contact fields.

## Summary by part of the repository

| Part | Level | What the AI did | What the team did |
|---|---|---|---|
| Pipeline code (`isd_pipeline/`, `tests/`, `demo/`, `deploy/`, `Dockerfile`) | AI-C | Wrote most of the code and the tests from the team's requirements. Proposed designs (persistent IDs, the report-gap rule, the history import) and fixed bugs found in testing. | Set the requirements and constraints, including read-only mail access, access only to files the app creates, and no contact details in exports. Took the business-rule questions (the report-gap rule, the history import, privacy) to the client, and required that no rule change without approval. Tested the pipeline against the live report emails and personal test accounts, reported wrong results, and asked for changes. |
| Power BI project (`powerbi/`) | AI-C | Generated the report and semantic-model files, the measures and the page layouts. | Chose the pages and measures. Opened, published and refreshed the report in Power BI, checked the numbers against `cli powerbi-check`, and reported layout and data problems that were then fixed. |
| Documentation (`docs/`, `README.md`, `dataset-documentation/`) | AI-G | Drafted the setup guides, the runbook, the schema and the dataset documentation from the code and from the team's answers. | Supplied the facts (client decisions, semester, team, contacts, links). Followed the Windows setup guide step by step on a Windows computer and reported steps that didn't match. Reviewed the drafts before they were committed. |

## Disclosures

Ivan Wiandt

AI-C. I used Claude Code to write most of the pipeline, its tests and the Power BI project from our requirements.
I set the requirements and the security and privacy constraints, took the business rules to the client for
decisions, and tested the pipeline against the live report emails and personal test accounts. I asked for fixes
when the results were wrong, and required that no business rule change without the client's approval.

Tool: Claude Code (Anthropic Claude)

Ivan Wiandt

AI-G. I used Claude Code to draft the documentation and the dataset documentation. I provided the facts, walked
through the Windows guide on a real machine to check every step, and reviewed and corrected the drafts before
committing them.

Tool: Claude Code (Anthropic Claude)

## Source control commits

Apart from Spark!'s initial template commit, the commits in this repository were made with Claude Code. Their
messages do not carry `AI-Attribution` trailers. This report is the attribution for those commits:

- `1604bae` Add ISD permit inspection pipeline, Power BI project and docs: AI-C (code), AI-G (docs)
- The commit that added this report, the README, the dataset documentation and the COLLABORATORS entry, and
  reworded the sign-in message: AI-G

From now on, commits should add the trailer the guidance describes, for example:

```
AI-Attribution: AI-C (https://langd0n.com/ai-attribution)
```

---

Ivan Wiandt

AI-G. Claude Code drafted this report from the project history and from my answers about scope. I chose what it
covers and checked the level and the description for each part.

Tool: Claude Code (Anthropic Claude)
