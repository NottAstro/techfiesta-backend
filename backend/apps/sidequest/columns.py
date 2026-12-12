"""Result-file columns (slice 4.8b; plan B.9 SB-6, FR-SQ-3d, 30, 30a, 30b).

The alias list is CODE, not configuration: a vendor's export is mapped once, when the platform is chosen
(ED-C7, SQC-1), by adding aliases here, with no schema change. A header is matched after lower-casing it and
dropping every character that is not a letter or a digit, so "Unique User ID", "unique_user_id" and "UUID"
need no separate entries for case or spacing (FR-SQ-28b: a hand-made file is tolerated).

Required (FR-SQ-30 minimum): the external handle (the join key, FR-SQ-35b), Unique User ID, participant name
(the column must exist; its content is never stored or compared, SB-3), event, festival day, attempt number,
difficulty level, accuracy and time taken. Optional ("where applicable" or "where the platform supplies
them", FR-SQ-30a): SAP ID, terminal, score, typing speed, error count and the platform's result identifier.
"""

from __future__ import annotations

import re

HANDLE = "handle"
UNIQUE_USER_ID = "unique_user_id"
SAP_ID = "sap_id"
NAME = "name"
EVENT = "event"
DAY = "day"
ATTEMPT_NUMBER = "attempt_number"
TIER = "tier"
ACCURACY = "accuracy"
TIME_TAKEN = "time_taken"
TERMINAL = "terminal"
SCORE = "score"
SPEED = "speed"
ERRORS = "errors"
RESULT_ID = "result_id"

REQUIRED = (HANDLE, UNIQUE_USER_ID, NAME, EVENT, DAY, ATTEMPT_NUMBER, TIER, ACCURACY, TIME_TAKEN)
OPTIONAL = (SAP_ID, TERMINAL, SCORE, SPEED, ERRORS, RESULT_ID)

# What the staff are told a missing column is called (FR-SQ-30b names the field).
DISPLAY = {
    HANDLE: "External Handle",
    UNIQUE_USER_ID: "Unique User ID",
    NAME: "Participant Name",
    EVENT: "Event ID",
    DAY: "Festival Day",
    ATTEMPT_NUMBER: "Attempt Number",
    TIER: "Difficulty Level",
    ACCURACY: "Accuracy",
    TIME_TAKEN: "Time Taken",
    SAP_ID: "SAP ID",
    TERMINAL: "Terminal ID",
    SCORE: "Score",
    SPEED: "Typing Speed",
    ERRORS: "Error Count",
    RESULT_ID: "Result ID",
}

ALIASES: dict[str, frozenset[str]] = {
    HANDLE: frozenset(
        "externalhandle handle platformhandle platformusername username userhandle externalusername "
        "loginname externalaccount".split()
    ),
    UNIQUE_USER_ID: frozenset("uniqueuserid uuid userid uniqueid uid techfiestaid".split()),
    SAP_ID: frozenset("sapid sap sapnumber sapno".split()),
    NAME: frozenset("participantname name fullname studentname candidatename".split()),
    EVENT: frozenset("eventid sidequestid event eventref sidequest eventreference questid".split()),
    DAY: frozenset("festivalday day daynumber attemptdate date festivaldate".split()),
    ATTEMPT_NUMBER: frozenset("attemptnumber attempt attemptno attemptnum attemptfortheday".split()),
    TIER: frozenset("difficultylevel difficulty tier level difficultytier tiercode".split()),
    ACCURACY: frozenset("accuracy accuracypercent accuracypct accuracyscore".split()),
    TIME_TAKEN: frozenset(
        "timetaken timetakensecs timetakenseconds timetakens completiontime time duration "
        "timetakenms timetakenmilliseconds completiontimems".split()
    ),
    TERMINAL: frozenset("terminalid terminal terminalcode terminalno".split()),
    SCORE: frozenset("score points".split()),
    SPEED: frozenset("typingspeed speed wpm speedwpm".split()),
    ERRORS: frozenset("errorcount errors mistakes numberoferrors".split()),
    RESULT_ID: frozenset("resultid externalresultid platformresultid externalid".split()),
}
# A time column whose header says so is in milliseconds; every other is in seconds (or `mm:ss`, `hh:mm:ss`).
MILLISECOND_ALIASES = frozenset({"timetakenms", "timetakenmilliseconds", "completiontimems"})

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_BY_ALIAS = {alias: field for field, aliases in ALIASES.items() for alias in aliases}


def normalise_header(value: object) -> str:
    return _NON_ALNUM.sub("", str(value).lower())


class HeaderError(Exception):
    """The header row maps two columns to one field (ambiguous): the file is refused, naming the field."""

    def __init__(self, field: str) -> None:
        super().__init__(field)
        self.field = field


def map_header(cells: dict[int, object]) -> tuple[dict[str, int], bool, list[str]]:
    """(field -> 1-based column, whether the time column is in milliseconds, missing required fields).
    Unknown columns are ignored (FR-SQ-28b). Two columns for one field raise `HeaderError`."""
    columns: dict[str, int] = {}
    milliseconds = False
    for column, raw in sorted(cells.items()):
        alias = normalise_header(raw)
        field = _BY_ALIAS.get(alias)
        if field is None:
            continue
        if field in columns:
            raise HeaderError(field)
        columns[field] = column
        if field == TIME_TAKEN:
            milliseconds = alias in MILLISECOND_ALIASES
    missing = [field for field in REQUIRED if field not in columns]
    return columns, milliseconds, missing
