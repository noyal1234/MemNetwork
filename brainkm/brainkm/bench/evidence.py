"""Only score evidence visible in the rendered pack, excluding the echoed question."""

from brainkm.models.schemas import ContextPackResponse


def retrieved_text(pack: ContextPackResponse) -> str:
    if pack.abstained or not pack.truncation.included_ids:
        return ""
    # Strip the exact echo first, including multiline queries with Markdown headings.
    body = pack.pack_text.partition(f"Query: {pack.query}\n")[2]
    sections = {"## Decisions & facts", "## Code neighborhood", "## Procedures"}
    evidence = []
    keep = False
    for line in body.splitlines():
        if line.startswith("## "):
            keep = line in sections
        elif keep:
            evidence.append(line)
    return "\n".join(evidence).strip()
