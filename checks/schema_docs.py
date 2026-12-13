"""Generate and verify the reference from the annotated public records."""

import ast
import sys
from pathlib import Path

import keibascraper as ks
from keibascraper import records

PATH = Path(__file__).resolve().parents[1] / "Schema.md"
INTRO = """# KeibaScraper 4 record reference

All keys are required. Missing values are `None`. IDs are strings. Dates and
times use Japan local time. Money in `Prize` is in 10,000 yen, payouts are
yen per 100 yen bet. Weights are kg, distances are metres, durations are seconds.

- `entry` and `result` return `RaceData = tuple[Race, list[Runner]]`.
  `pre_rating` is the pre-race rating on a Grade 1 entry. `rating` measures
  performance in that race and appears in results and horse history when published.
- `horse` returns `HorseData = tuple[Horse, list[tuple[Race, Runner]]]`.
  A start without a JRA result link keeps its pair and has two null race IDs.
  `Runner.sex` comes from the start, `Horse.sex` from the current profile.
  `owner` and `breeder` belong to the horse profile only. For other runners,
  use `load("result", race_id)` when a JRA result is available.
- `odds` returns `OddsData` with eight `BetType` market lists, `race_id` and `source_time`.
  All rows share the requested race ID, also returned when every list is empty.
  The snapshot time is the most frequent non-null row time across all markets.
  Ties follow `BetType` order. With no timed rows, the snapshot time is `None`.
  Before betting opens, all eight lists are empty.
  Use the race ID, market and `numbers` for payout matching. Bracket bets use
  frame numbers. Exacta and trifecta preserve finish order. All others use
  ascending numbers. A single selection is a one-element tuple.
- Only place and wide use `odds_min` and `odds_max`.
- `Odds.source_time` is a JST sorting value. Advance odds use `time(0, 0)`,
  which counts toward the snapshot mode. Live odds use the JRA update time
  when the update date matches `race_id[:8]`, otherwise `time(0, 0)`.
  Time-only quotes use the original JST fetch date for this comparison.
  Final odds use the displayed race start time on every row, or `None` if
  unavailable. This value does not establish when final odds were published.
- `head_count` counts listed rows on entry/result screens, including
  withdrawals. Horse history uses the count printed in each history row.
  `win_popularity` reflects the screen at the time it was published.
- `corner_order` preserves the whole field's notation. `corner_positions`
  lists the individual runner's positions. Both follow source order.
"""


def render():
    source = Path(records.__file__).read_text(encoding="utf-8")
    lines = [INTRO]
    for node in ast.parse(source).body:
        if not isinstance(node, ast.ClassDef):
            continue
        record = getattr(ks, node.name)
        fields = [field for field in node.body if isinstance(field, ast.AnnAssign)]
        if [f.target.id for f in fields] != list(record.__annotations__):
            raise ValueError(node.name)
        lines.extend([f"## {node.name}", "", "| Key | Python type |", "|---|---|"])
        for field in fields:
            annotation = ast.unparse(field.annotation).replace("|", r"\|")
            lines.append(f"| `{field.target.id}` | `{annotation}` |")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        PATH.write_text(render(), encoding="utf-8")
    elif PATH.read_text(encoding="utf-8") != render():
        raise SystemExit("Run python -m checks.schema_docs --write to refresh Schema.md")
