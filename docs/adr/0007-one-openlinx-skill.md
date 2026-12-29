# One OpenLinx Skill with guidance by topic

Accepted on 2026-12-29.

OpenLinx ships one self-contained `openlinx` Skill per supported agent target.
A short `SKILL.md` explains how to choose a Workspace and a Crawl, respect the
user's limits and find the relevant topic. The agent reads the bundled
guidance for that question as needed. Each topic explains what evidence to
collect, how to interpret it, where the evidence runs out and how to verify
a fix.

For a question that spans several topics, the agent combines the relevant
guidance and reuses the same evidence. For example, two Pages can link to
each other and each have an incoming Link, yet neither may be reachable from
the entrance the user cares about. The agent needs the entrance, the Links
and redirects, and enough coverage to draw a conclusion. The Skill can also
direct the agent to check whether robots.txt limited that coverage.

## Responsibilities

- **OpenLinx** collects the evidence and implements shared, reproducible
  calculations. Rules apply defined conditions and produce Issues.
- **SQL recipes** use `linx sql` to read the selected Crawl through the
  [public schema](0002-sqlite-crawl-store-public-schema.md). A recipe can
  answer a narrower question without creating Issues or changing the Health
  Score.
- **The user's agent** follows the Skill, checks coverage and exceptions,
  asks for site-specific goals where necessary and explains its conclusions.
  [OpenLinx never calls an LLM](0004-tool-never-calls-an-llm.md).

## Considered Options

- **A separate OpenLinx Skill for each audit task.** Users would have to
  choose and update several packages. Their instructions for selecting a
  Crawl and handling incomplete evidence could drift apart.
- **Every procedure in `SKILL.md`.** Each new topic would add material the
  agent has to read even for an unrelated question.

## Consequences

- Maintain each method in one place. A method can also ship as an independent
  SEO Skill. OpenLinx includes only the reviewed material it needs. Its users
  need no other Skill, research database or runtime download of instructions.
- For an external method, record the source, version, digest and applicable
  licence notices with the reviewed input in the repository. Update it
  explicitly from that source. A clean checkout must be sufficient to render
  the Skill. Keep CLI facts in the existing generator and its metadata.
- Test recipes against known results, including cases where evidence is
  missing. Propose a shared calculation or a new Rule through OpenSpec when
  its inputs, meaning and tests are clear.
- Develop and test the generated Skill in a temporary directory. Only a
  [release commit](../skill.md#generation) refreshes `skills/openlinx/`.
