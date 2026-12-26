# KeibaScraper 4 record reference

All keys are required. Missing values are `None`. IDs are strings. Dates and
times use Japan local time. Money in `Prize` is in 10,000 yen, payouts are
yen per 100 yen bet. Weights are kg, distances are metres, durations are seconds.

- `entry` and `result` return `RaceData = tuple[Race, list[Runner]]`.
  `pre_rating` is the pre-race rating on a Grade 1 entry. `rating` measures
  performance in that race and appears in results and horse history when published.
  `Runner.blinkers` records the marker in the current race (absent marker: `False`,
  missing display cell: `None`). `Runner.training_center` is the affiliation printed
  next to the trainer. `Race.incidents` lists the Japanese result notes in display
  order, or `None` when unpublished. All three fields are `None` in horse history.
- `horse` returns `HorseData = tuple[Horse, list[tuple[Race, Runner]]]`.
  A start without a JRA result link uses the same [synthetic race ID](#synthetic-race-ids)
  for both records. Both IDs are `None` if the date is also missing.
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
- `votes` returns `VotesData` with `race_id` and the same eight market lists.
  Use the same selection keys as odds. Unavailable markets are empty lists.
  `votes` counts 100-yen units and `amount_yen` includes any refunded amount.
  A dash means both fields are `None`. Parenthesized counts have `refunded=True`.
  `total_votes` excludes refunds and repeats on every row of that market.
  `vote_share` is the fraction of that total, or `None` for refunds and missing counts.
  `popularity` ranks positive valid counts (1, 2, 2, 4), otherwise `None`.
  `is_winner` marks each winning selection. These are post-race data.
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

## 即PAT

- `PatClient.balance()` returns the displayed purchase limit in yen.
- `history()` returns `list[PatReceipt]` for the current PAT betting day.
  The category is the displayed label. Receipt numbers are strings, including leading zeros.
- `deposit(amount_yen)` requests a real transfer from the registered bank.
  `PatDeposit.deposit_number` is the ordinal shown by PAT for the betting day.
  `accepted` means PAT acknowledged the instruction and issued a `receipt_id`,
  preserved as a string. Bank processing can still be pending. For `unknown`,
  `receipt_id` is `None`. Check the official transfer history and do not retry.
- `PatOrder(race_id, bets)` checks the ID format and selections offline. Inspect
  `order.race_id`, `order.bets` (a copy of the normalized list of `PatBet`) and
  `order.total_amount_yen`. Selection rules match odds. Stakes are in yen.
- `purchase(order)` submits a single-use order. `purchase(race_id, bets)` creates
  a new order on each call. Both accept a timezone-aware `confirm_before` keyword.
- `PatPurchase` contains the normalized request and its total in yen. Only
  `accepted` includes a verified receipt number. `rejected` means PAT explicitly
  refused the entire order. An `unknown` order may have been accepted.
  Check the official history before taking further action. Never retry automatically.

## Synthetic race IDs

The format is `YYYYMMDD` + `X` + seven uppercase Base32 characters.
Use these IDs only for history. The race lookup APIs require 16 decimal digits.

1. Build an array in the order `[YYYYMMDD, place, race_name, surface, distance_m]`.
   The date is a string, the distance is an integer and missing fields use JSON `null`.
   Normalize text to Unicode NFKC and strip surrounding whitespace.
2. Encode compact JSON as UTF-8 with no ASCII escaping of non-ASCII characters.
   For example, `["20260522","園田","3歳C1二","ダ",1400]` gives `20260522XLW5Q23W`.
3. Compute SHA-256, Base32-encode the raw digest and take the first seven characters.

The horse, finishing position, grade, field size and track condition do not affect the ID.
Identical inputs yield identical IDs even for distinct races. Corrections to the
five inputs can change an ID. Keep the original history pairs when matching is ambiguous.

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
| `incidents` | `list[str] \| None` |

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
| `training_center` | `str \| None` |
| `blinkers` | `bool \| None` |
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

## Vote

| Key | Python type |
|---|---|
| `race_id` | `str` |
| `numbers` | `tuple[int, ...]` |
| `votes` | `int \| None` |
| `amount_yen` | `int \| None` |
| `total_votes` | `int` |
| `vote_share` | `float \| None` |
| `popularity` | `int \| None` |
| `is_winner` | `bool` |
| `refunded` | `bool` |

## VotesData

| Key | Python type |
|---|---|
| `race_id` | `str` |
| `win` | `list[Vote]` |
| `place` | `list[Vote]` |
| `bracket` | `list[Vote]` |
| `quinella` | `list[Vote]` |
| `wide` | `list[Vote]` |
| `exacta` | `list[Vote]` |
| `trio` | `list[Vote]` |
| `trifecta` | `list[Vote]` |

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

## PatBet

| Key | Python type |
|---|---|
| `bet_type` | `BetType` |
| `numbers` | `tuple[int, ...]` |
| `amount_yen` | `int` |

## PatPurchase

| Key | Python type |
|---|---|
| `race_id` | `str` |
| `bets` | `list[PatBet]` |
| `total_amount_yen` | `int` |
| `status` | `Literal['accepted', 'rejected', 'unknown']` |
| `receipt_number` | `str \| None` |

## PatReceipt

| Key | Python type |
|---|---|
| `category` | `str` |
| `receipt_number` | `str` |
| `received_at` | `time` |

## PatDeposit

| Key | Python type |
|---|---|
| `amount_yen` | `int` |
| `deposit_number` | `int` |
| `status` | `Literal['accepted', 'unknown']` |
| `receipt_id` | `str \| None` |
