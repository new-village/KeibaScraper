# KeibaScraper 4 record reference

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
  Ties follow `BetType` order. If final odds have no update times, the snapshot
  uses the start time shown by JRA. It stays `None` before betting opens or if
  the start time is also missing.
  Use the race ID, market and `numbers` for payout matching. Bracket bets use
  frame numbers. Exacta and trifecta preserve finish order. All others use
  ascending numbers. A single selection is a one-element tuple.
- Only place and wide use `odds_min` and `odds_max`. Each row retains the
  JRA update time, or `None` when no clock is displayed on final odds.
- `head_count` counts listed rows on entry/result screens, including
  withdrawals. Horse history uses the count printed in each history row.
  `win_popularity` reflects the screen at the time it was published.
- `corner_order` preserves the whole field's notation. `corner_positions`
  lists the individual runner's positions. Both follow source order.

## Payout

| Key | Python type |
|---|---|
| `bet_type` | `BetType` |
| `numbers` | `tuple[int, ...]` |
| `payout_yen` | `int` |
| `popularity` | `int \| None` |

## Refund

| Key | Python type |
|---|---|
| `horse_numbers` | `list[int] \| None` |
| `bracket_numbers` | `list[int] \| None` |
| `description` | `str` |

## Prize

| Key | Python type |
|---|---|
| `rank` | `int` |
| `amount` | `float` |

## CornerOrder

| Key | Python type |
|---|---|
| `corner` | `int` |
| `order` | `str` |

## CornerPosition

| Key | Python type |
|---|---|
| `corner` | `int` |
| `position` | `int` |

## Race

| Key | Python type |
|---|---|
| `race_id` | `str \| None` |
| `race_date` | `date \| None` |
| `race_time` | `time \| None` |
| `track_code` | `str \| None` |
| `place` | `str \| None` |
| `meeting` | `int \| None` |
| `meeting_day` | `int \| None` |
| `race_number` | `int \| None` |
| `race_name` | `str \| None` |
| `head_count` | `int \| None` |
| `grade` | `str \| None` |
| `age_condition` | `str \| None` |
| `race_class` | `str \| None` |
| `eligibility` | `str \| None` |
| `weight_rule` | `str \| None` |
| `surface` | `str \| None` |
| `distance_m` | `int \| None` |
| `direction` | `str \| None` |
| `course_detail` | `str \| None` |
| `weather` | `str \| None` |
| `track_condition` | `str \| None` |
| `prizes_man_yen` | `list[Prize] \| None` |
| `bonuses_man_yen` | `list[Prize] \| None` |
| `lap_times` | `list[float] \| None` |
| `race_last_4f` | `float \| None` |
| `race_last_3f` | `float \| None` |
| `corner_order` | `list[CornerOrder] \| None` |
| `payouts` | `list[Payout] \| None` |
| `refunds` | `list[Refund] \| None` |

## Runner

| Key | Python type |
|---|---|
| `race_id` | `str \| None` |
| `horse_id` | `str \| None` |
| `horse_name` | `str \| None` |
| `bracket` | `int \| None` |
| `horse_number` | `int \| None` |
| `sex` | `str \| None` |
| `age` | `int \| None` |
| `jockey_id` | `str \| None` |
| `jockey_name` | `str \| None` |
| `trainer_id` | `str \| None` |
| `trainer_name` | `str \| None` |
| `burden` | `float \| None` |
| `weight` | `int \| None` |
| `weight_diff` | `int \| None` |
| `weight_note` | `str \| None` |
| `win_popularity` | `int \| None` |
| `pre_rating` | `int \| None` |
| `status` | `str \| None` |
| `rank` | `int \| None` |
| `finish_time_sec` | `float \| None` |
| `margin` | `str \| None` |
| `corner_positions` | `list[CornerPosition] \| None` |
| `estimated_last_3f` | `float \| None` |
| `rating` | `int \| None` |

## Odds

| Key | Python type |
|---|---|
| `race_id` | `str` |
| `numbers` | `tuple[int, ...]` |
| `odds` | `float \| None` |
| `odds_min` | `float \| None` |
| `odds_max` | `float \| None` |
| `source_time` | `time \| None` |
| `odds_note` | `str \| None` |

## OddsData

| Key | Python type |
|---|---|
| `race_id` | `str` |
| `source_time` | `time \| None` |
| `win` | `list[Odds]` |
| `place` | `list[Odds]` |
| `bracket` | `list[Odds]` |
| `quinella` | `list[Odds]` |
| `wide` | `list[Odds]` |
| `exacta` | `list[Odds]` |
| `trio` | `list[Odds]` |
| `trifecta` | `list[Odds]` |

## Horse

| Key | Python type |
|---|---|
| `horse_id` | `str` |
| `horse_name` | `str` |
| `birth_date` | `date \| None` |
| `sex` | `str \| None` |
| `coat_color` | `str \| None` |
| `owner` | `str \| None` |
| `breeder` | `str \| None` |
| `birthplace` | `str \| None` |
| `sire_id` | `str \| None` |
| `sire_name` | `str \| None` |
| `dam_id` | `str \| None` |
| `dam_name` | `str \| None` |
| `damsire_id` | `str \| None` |
| `damsire_name` | `str \| None` |
| `granddam_id` | `str \| None` |
| `granddam_name` | `str \| None` |
