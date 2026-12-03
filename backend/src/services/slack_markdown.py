"""Convert Slack mrkdwn (what cron jobs produce) to standard Markdown."""

import re

_SLACK_LINK = re.compile(r"<(https?://[^|>\s]+)\|([^>]+)>")
_SLACK_BOLD = re.compile(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])")
_BOLD_LINE = re.compile(r"^\*\*(.+)\*\*$")


def slack_to_markdown(text: str) -> str:
    """Inline conversion: links and bold. Chat clients render the result."""

    def link(m: re.Match) -> str:
        label = m.group(2).replace("[", "\\[").replace("]", "\\]")
        return f"[{label}]({m.group(1)})"

    text = _SLACK_LINK.sub(link, text)
    text = _SLACK_BOLD.sub(r"**\1**", text)
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def slack_to_markdown_document(text: str) -> str:
    """A Slack message as a standalone Markdown document (an artifact).

    Slack shows every line break, Markdown joins single lines into one paragraph, so
    line structure is made explicit: a bold first line becomes the # title, other bold
    lines ## headings, "•" bullets list items, and remaining lines separate paragraphs.
    """
    out: list[str] = []
    for index, line in enumerate(slack_to_markdown(text).splitlines()):
        stripped = line.strip()
        heading = _BOLD_LINE.match(stripped)
        if heading:
            out += ["", f"{'#' if index == 0 else '##'} {heading.group(1)}", ""]
        elif stripped.startswith("• "):
            out.append(f"- {stripped[2:]}")
        elif stripped:
            out += [stripped, ""]
        else:
            out.append("")
    # Collapse the blank runs the rules above create.
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"
