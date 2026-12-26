"""Public v4 records. All keys are present, unpublished fields have value None."""

from datetime import date, time
from typing import Literal, TypedDict

BetType = Literal["win", "place", "bracket", "quinella", "wide", "exacta", "trio", "trifecta"]


class Payout(TypedDict):
    bet_type: BetType
    numbers: tuple[int, ...]  # 枠連だけ枠番。順序のある券種は着順を維持
    payout_yen: int
    popularity: int | None


class Refund(TypedDict):
    horse_numbers: list[int] | None
    bracket_numbers: list[int] | None
    description: str  # JRAの返還表示


class Prize(TypedDict):
    rank: int
    amount: float  # 万円


class CornerOrder(TypedDict):
    corner: int
    order: str  # 通過順の記号を含む原文


class CornerPosition(TypedDict):
    corner: int
    position: int


class Race(TypedDict):
    race_id: str | None  # JRAの16桁ID。結果リンクのない履歴は日付付きの疑似ID、日付もなければNone
    race_date: date | None
    race_time: time | None  # 発走時刻（日本時間）
    track_code: str | None
    place: str | None
    meeting: int | None
    meeting_day: int | None
    race_number: int | None
    race_name: str | None
    head_count: int | None  # 掲載された頭数
    grade: str | None
    age_condition: str | None
    race_class: str | None
    eligibility: str | None
    weight_rule: str | None
    surface: str | None
    distance_m: int | None
    direction: str | None
    course_detail: str | None
    weather: str | None
    track_condition: str | None
    prizes_man_yen: list[Prize] | None  # 着順ごとの本賞金（万円）
    bonuses_man_yen: list[Prize] | None  # 着順ごとの付加賞（万円）
    lap_times: list[float] | None  # JRAの掲載順、秒
    race_last_4f: float | None
    race_last_3f: float | None
    corner_order: list[CornerOrder] | None
    payouts: list[Payout] | None
    refunds: list[Refund] | None
    incidents: list[str] | None  # 結果の「競走中の出来事等」を掲載順に収録


class Runner(TypedDict):
    race_id: str | None
    horse_id: str | None
    horse_name: str | None
    bracket: int | None
    horse_number: int | None
    sex: str | None  # その出走の性齢欄。現在の性別で補完しない
    age: int | None
    jockey_id: str | None
    jockey_name: str | None
    trainer_id: str | None
    trainer_name: str | None
    training_center: str | None  # 調教師名に併記された所属（美浦・栗東など）
    blinkers: bool | None  # 今回のブリンカー着用表示。表示欄がない場合はNone
    burden: float | None  # 負担重量（kg）
    weight: int | None  # 今回の馬体重（kg）
    weight_diff: int | None
    weight_note: str | None  # 計不など
    win_popularity: int | None
    pre_rating: int | None  # GⅠ出馬表のプレレーティング
    status: str | None  # 取消、除外、中止、失格など、現在の表示
    rank: int | None
    finish_time_sec: float | None
    margin: str | None  # ハナ、クビ、同着など
    corner_positions: list[CornerPosition] | None
    estimated_last_3f: float | None  # この馬の推定上り（秒）
    rating: int | None  # 結果・出走履歴に掲載された当該レースの評価


RaceData = tuple[Race, list[Runner]]


class Odds(TypedDict):
    race_id: str
    numbers: tuple[int, ...]  # Payout と共通。単勝・複勝も1要素のタプル
    odds: float | None  # 複勝・ワイドでは None
    odds_min: float | None  # 複勝・ワイドのみ
    odds_max: float | None  # 複勝・ワイドのみ
    source_time: time | None  # 前日以前は00:00、当日はJRA更新時刻、最終は発走時刻（日本時間）
    odds_note: str | None  # 買い目に対する倍率以外の表示


class OddsData(TypedDict):
    race_id: str  # 全買い目に共通のレースID。発売前でも取得可能
    source_time: time | None  # 全買い目のsource_timeの最頻値。発売前はNone
    win: list[Odds]
    place: list[Odds]
    bracket: list[Odds]
    quinella: list[Odds]
    wide: list[Odds]
    exacta: list[Odds]
    trio: list[Odds]
    trifecta: list[Odds]


class Vote(TypedDict):
    race_id: str
    numbers: tuple[int, ...]  # Odds と同じ買い目
    votes: int | None  # 100円単位。横線はNone、0票とは区別する
    amount_yen: int | None  # 返還行は返還額
    total_votes: int  # 同一券種の有効総票数（返還分を除く）
    vote_share: float | None  # 有効票に対する割合（0〜1）
    popularity: int | None  # 票数の降順、同票は同順位
    is_winner: bool
    refunded: bool  # 返還票数の記載あり


class VotesData(TypedDict):
    race_id: str
    win: list[Vote]
    place: list[Vote]
    bracket: list[Vote]
    quinella: list[Vote]
    wide: list[Vote]
    exacta: list[Vote]
    trio: list[Vote]
    trifecta: list[Vote]


class Horse(TypedDict):
    horse_id: str
    horse_name: str
    birth_date: date | None
    sex: str | None  # 競走馬ページの取得時点の性別
    coat_color: str | None
    owner: str | None
    breeder: str | None
    birthplace: str | None
    sire_id: str | None
    sire_name: str | None
    dam_id: str | None
    dam_name: str | None
    damsire_id: str | None
    damsire_name: str | None
    granddam_id: str | None  # 母の母
    granddam_name: str | None


# 競走馬ページの1走は、そのレースと対象馬の出走行を対にして返す。
# 疑似IDは異なるレースで一致することがあるため、元の組を維持する。
HorseData = tuple[Horse, list[tuple[Race, Runner]]]


class PatBet(TypedDict):
    bet_type: BetType
    numbers: tuple[int, ...]
    amount_yen: int


class PatPurchase(TypedDict):
    race_id: str
    bets: list[PatBet]
    total_amount_yen: int
    status: Literal["accepted", "rejected", "unknown"]
    receipt_number: str | None


class PatReceipt(TypedDict):
    category: str
    receipt_number: str
    received_at: time


class PatDeposit(TypedDict):
    amount_yen: int
    deposit_number: int
    status: Literal["accepted", "unknown"]
    receipt_id: str | None
