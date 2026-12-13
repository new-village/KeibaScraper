"""Public record types. Rows are ordinary dictionaries with all keys present."""

from typing import List, Optional, Tuple, TypedDict, Union


class Race(TypedDict):
    id: str
    race_number: Optional[int]
    race_name: Optional[str]
    race_date: Optional[str]
    race_time: Optional[str]
    type: Optional[str]
    length: Optional[int]
    length_class: Optional[str]
    handed: Optional[str]
    weather: Optional[str]
    condition: Optional[str]
    place: Optional[str]
    course: Optional[str]
    round: Optional[int]
    days: Optional[int]
    head_count: Optional[int]
    max_prize: Optional[float]


class Entry(TypedDict):
    race_id: str
    bracket: Optional[int]
    horse_number: Optional[int]
    horse_id: Optional[str]
    horse_name: Optional[str]
    gender: Optional[str]
    age: Optional[int]
    burden: Optional[float]
    jockey_id: Optional[str]
    jockey_name: Optional[str]
    trainer_id: Optional[str]
    trainer_name: Optional[str]
    weight: Optional[int]
    weight_diff: Optional[int]
    id: Optional[str]


class Result(TypedDict):
    race_id: str
    rank: Optional[int]
    bracket: Optional[int]
    horse_number: Optional[int]
    horse_id: Optional[str]
    horse_name: Optional[str]
    gender: Optional[str]
    age: Optional[int]
    burden: Optional[float]
    jockey_id: Optional[str]
    jockey_name: Optional[str]
    rap_time: Optional[float]
    diff_time: Optional[float]
    passage_rank: Optional[str]
    last_3f: Optional[float]
    weight: Optional[int]
    weight_diff: Optional[int]
    trainer_id: Optional[str]
    trainer_name: Optional[str]
    prize: float
    id: Optional[str]


class Odds(TypedDict):
    race_id: str
    horse_number: int
    win: Optional[float]
    show_min: Optional[float]
    show_max: Optional[float]
    id: str


class Horse(TypedDict):
    id: str
    father_id: Optional[str]
    father_name: Optional[str]
    mother_id: Optional[str]
    mother_name: Optional[str]
    f_father_id: Optional[str]
    f_father_name: Optional[str]
    f_mother_id: Optional[str]
    f_mother_name: Optional[str]
    m_father_id: Optional[str]
    m_father_name: Optional[str]
    m_mother_id: Optional[str]
    m_mother_name: Optional[str]


class History(TypedDict):
    horse_id: str
    race_date: Optional[str]
    place: Optional[str]
    round: Optional[int]
    days: Optional[int]
    weather: Optional[str]
    race_number: Optional[int]
    race_id: Optional[str]
    race_name: Optional[str]
    head_count: Optional[int]
    bracket: Optional[int]
    horse_number: Optional[int]
    win_odds: Optional[float]
    popularity: Optional[int]
    rank: Optional[int]
    jockey_id: Optional[str]
    jockey_name: Optional[str]
    burden: Optional[float]
    type: Optional[str]
    length: Optional[int]
    length_class: Optional[str]
    course: Optional[str]
    condition: Optional[str]
    rap_time: Optional[float]
    passage_rank: Optional[str]
    last_3f: Optional[float]
    weight: Optional[int]
    weight_diff: Optional[int]
    prize: float
    id: Optional[str]


EntryData = Tuple[List[Race], List[Entry]]
ResultData = Tuple[List[Race], List[Result]]
HorseData = Tuple[List[Horse], List[History]]
OddsData = List[Odds]
LoadData = Union[EntryData, ResultData, HorseData, OddsData]
