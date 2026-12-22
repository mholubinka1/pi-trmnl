"""Which stations a National Rail incident of planned work affects, from its free
text and the station's own trains."""

import html
import itertools
import re
from collections.abc import Collection, Iterator
from enum import Enum

from dashboard_feed.rail import Train

_BETWEEN = re.compile(r"\bbetween\b", re.IGNORECASE)
# What follows a "between": each side runs up to whatever ends the stretch.
_SIDES = re.compile(
    r"\s*(.+?) and (?:also )?(.+?)(?= and\s*$| on \w+day| via |[.;:]|$)"
)
_TIMED = re.compile(r"\b\d\d[:.]?\d\d (.+?) to (.+?)(?= on | from |, |[.;:]|$)")
# Places a summary gives without a stretch or a timed train.
_PLACED = re.compile(r"\b(?:at|via|to / from(?: / via)?) (.+?)(?= from \w+day|$)")
_VIA = re.compile(r"\bvia ([A-Z][\w'&-]*(?: [A-Z(][\w'&()-]*)*)")
# A sentence saying trains are stopped or replaced: all its stretches are affected.
_STOPPED = re.compile(
    r"\bno (?:[\w/-]+ ){0,5}?(?:trains|services?)\b|will not run|replace|taking place"
    r"|\bclosed|\bclosure",
    re.IGNORECASE,
)
# A sentence saying how some trains are changed: only the first "between" says which,
# as a later one is where they go instead.
_CHANGED = re.compile(r"divert|terminate|will not call", re.IGNORECASE)
_OF_TRAINS = re.compile(r"\b(?:trains|services?)\b.{0,40}\bbetween\b", re.IGNORECASE)
# One train by its time, "23:45 A to B" or "23:45 from A"; not a time of day alone.
_TIMED_TRAIN = re.compile(
    r"\b\d\d[:.]?\d\d (?:from [A-Z]|[A-Z][\w'&()-]*(?: [A-Z(&][\w'&()-]*)* to [A-Z])"
)
_DIVERTED_BETWEEN = re.compile(r"\b(divert(?:ed)?) between\b", re.IGNORECASE)
# A sentence giving other ways to travel: bus routes, and where tickets are accepted.
# The places in it say nothing of the trains.
_OTHER_TRAVEL = re.compile(r"bus(?:es)? routes?|tickets?\b|you can use", re.IGNORECASE)
# The capitalised word a single space before a place, or after it, in brackets or not,
# and those that are no part of its name.
_WORD_BEFORE = re.compile(r"(?<![\w'-])([A-Z][\w'-]*) $")
_WORD_AFTER = re.compile(r" \(?([A-Z][\w'-]*|&)")
_OPENERS_PREPOSITIONS_AND_DAYS = (
    "A After All Also Alternatively An And Are As At Before Between Both Buses But By"
    " Calling During For From If In Into Is Near No Not Of On Only Or Please Some The"
    " Then This Through To Trains Until Via When While"
    " Monday Tuesday Wednesday Thursday Friday Saturday Sunday"
    " Mon Tue Tues Wed Thu Thurs Fri Sat Sun"
)
_NOT_OF_A_NAME = frozenset(_OPENERS_PREPOSITIONS_AND_DAYS.split())
_BLOCK = re.compile(r"(<li\b[^>]*>)|</?(?:p|h\d)\b[^>]*>", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.:;])\s+")
_LEADS_A_LIST = re.compile(r"\bbetween\s*:$", re.IGNORECASE)


class Reach(Enum):
    """How near to a station planned work comes."""

    AT_STATION = "at the station"
    FURTHER_ALONG = "further along its trains' way"


def plain(markup: str) -> str:
    """The text of an HTML fragment, on one line."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", markup)).split())


def plain_blocks(markup: str) -> str:
    """The text of an HTML fragment, on one line, with a semicolon between its
    paragraphs."""
    return "; ".join(filter(None, (plain(b or "") for b in _BLOCK.split(markup)[::2])))


def _spellings(place: str) -> list[str]:
    """How a place on a board may be written: "Ash (Intl)" is also "Ash" and "Ash
    International"."""
    name, bracket, qualifier = place.partition(" (")
    if not bracket:
        return [place]
    qualifier = qualifier.removesuffix(")").replace("Intl", "International")
    return [place, f"{name} {qualifier}", name]


def _mentions(text: str, place: str) -> bool:
    """Whether text names place itself, not only a longer name that includes it."""
    written = "|".join(map(re.escape, _spellings(place)))
    # Not followed by a note that trains pass through, "Ash (not calling)", nor the month
    # of a date, "14 March", which is a station too. " Low Level" or " High Level" after
    # it names the station's own platforms.
    whole = (
        rf"(?<![\w-])(?<! \d )(?<! \d\d )(?:{written})(?: (?:Low|High) Level)?"
        r"(?![\w-])(?! \([^)]*not calling)"
    )
    for found in re.finditer(whole, text):
        # More of a name: "North Ash", "Ash Vale", "Ash (Kent)"; not "Ash (Sunday)".
        beside = (
            _WORD_BEFORE.search(text, 0, found.start()),
            _WORD_AFTER.match(text, found.end()),
        )
        if all(not word or word[1] in _NOT_OF_A_NAME for word in beside):
            return True
    return False


def _sentences(markup: str) -> Iterator[tuple[str, bool]]:
    """An HTML fragment's sentences, each block element's apart, with whether it is a
    list item."""
    parts = [None, *_BLOCK.split(markup)]
    item = False
    for tag, block in zip(parts[::2], parts[1::2]):
        item = item or tag is not None
        if text := plain(block or ""):
            for sentence in _SENTENCE_END.split(text):
                yield sentence, item
            item = False


def _about_trains(markup: str) -> Iterator[tuple[str, str]]:
    """An HTML fragment's sentences, without those giving other ways to travel, each
    with the sentence that leads its list, or itself if it is not an item of one."""
    lead = ""
    for sentence, item in _sentences(markup):
        if not item:
            lead = sentence
        if not _OTHER_TRAVEL.search(sentence) and not _OTHER_TRAVEL.search(lead):
            yield sentence, lead


def _which_stretches_count(sentence: str) -> bool | None:
    """Whether all of a sentence's stretches count (True), only its first "between"
    (False), or none (None)."""
    if _STOPPED.search(sentence):
        return True
    if _CHANGED.search(sentence) and _OF_TRAINS.search(sentence):
        return False
    return None


def _without_diversion(sentence: str) -> str:
    """The sentence without the "between" that says where a timed train is sent
    instead."""
    if _TIMED_TRAIN.search(sentence):
        return _DIVERTED_BETWEEN.sub(r"\1", sentence)
    return sentence


def _judged(summary: str, description: str) -> Iterator[tuple[str, bool]]:
    """The sentences that may give an affected stretch, with whether all of one's
    stretches count, or only its first "between". An item of a list led by
    "between:" reads as "between <item>", and counts as its lead does."""
    yield _without_diversion(summary), True
    for sentence, lead in _about_trains(description):
        every = _which_stretches_count(lead) if _LEADS_A_LIST.search(lead) else None
        if every is None:
            every = _which_stretches_count(sentence)
        else:
            sentence = f"between {sentence}"
        if every is not None:
            yield _without_diversion(sentence), every


def _stretches(sentence: str, every: bool) -> Iterator[tuple[str, str, str]]:
    """Each stretch's two sides, and the text that says which way it goes."""
    for after in _BETWEEN.split(sentence)[1:][: None if every else 1]:
        if sides := _SIDES.match(after):
            yield sides[1], sides[2], after
    if every:
        for timed in _TIMED.finditer(sentence):
            yield timed[1], timed[2], sentence[timed.start() :]


def _links(
    one: set[str], other: set[str], station: str, trains: Collection[Train]
) -> bool:
    """Whether a stretch from a place in one to a place in other takes in station:
    it ends there; or one train links its ends, having started at one before calling
    at the other; or they are on trains that leave station in opposite directions, one
    of which started at a later stop of the other."""
    if (station in one and other - {station}) or (station in other and one - {station}):
        return True
    if any(
        (one & train.origins and other & set(train.later_stops))
        or (other & train.origins and one & set(train.later_stops))
        for train in trains
    ):
        return True
    to_one = [train for train in trains if one & set(train.later_stops)]
    to_other = [train for train in trains if other & set(train.later_stops)]
    return any(
        set(first.later_stops).isdisjoint(second.later_stops)
        and bool(
            first.origins & set(second.later_stops)
            or second.origins & set(first.later_stops)
        )
        for first, second in itertools.product(to_one, to_other)
    )


def _is_on_the_way(
    via: str, ends: set[str], station: str, trains: Collection[Train]
) -> bool:
    """Whether via names station, or a stop that one of its trains makes before one of
    a stretch's ends and after neither. A stop after one is on a way between them that
    does not cross station."""
    return _mentions(via, station) or any(
        _mentions(via, stop)
        and ends.isdisjoint(train.later_stops[:place])
        and not ends.isdisjoint(train.later_stops[place + 1 :])
        for train in trains
        for place, stop in enumerate(train.later_stops)
    )


def _sides(
    sentence: str, every: bool, station: str, trains: Collection[Train]
) -> Iterator[tuple[set[str], set[str], bool]]:
    """The places on each side of the sentence's stretches, going by one operator's
    trains, and whether the stretch may cross station; one by a place that none of the
    trains serves is left out."""
    places = {station}.union(
        *(train.origins.union(train.later_stops) for train in trains)
    )
    for first, second, onward in _stretches(sentence, every):
        # A "via" after "diverted" is where trains go instead.
        via = _VIA.search(onward.partition("divert")[0])
        if via and not any(_mentions(via[1], place) for place in places):
            continue
        one, other = (
            {place for place in places if _mentions(side, place)}
            for side in (first, second)
        )
        crosses = not via or _is_on_the_way(via[1], one | other, station, trains)
        yield one, other, crosses


def _placed_later(summary: str, trains: Collection[Train]) -> bool:
    """Whether a summary with no stretch puts the work at a later stop."""
    if _BETWEEN.search(summary):
        return False
    stops = set().union(*(train.later_stops for train in trains))
    return any(
        _mentions(placed[1], stop)
        for placed in _PLACED.finditer(summary)
        for stop in stops
    )


def _reach_by(
    summary: str,
    description: str,
    route: str,
    station: str,
    trains: Collection[Train],
) -> Reach | None:
    """How near planned work comes to station, going by one operator's trains."""
    further = False
    for sentence, every in _judged(summary, description):
        for one, other, crosses in _sides(sentence, every, station, trains):
            if crosses and _links(one, other, station, trains):
                return Reach.AT_STATION
            further = further or any(
                one & set(train.later_stops) and other & set(train.later_stops)
                for train in trains
            )
    # The route text is too loose to put work at the station.
    further = (
        further
        or _placed_later(summary, trains)
        or any(
            crosses and _links(one, other, station, trains)
            for one, other, crosses in _sides(route, True, station, trains)
        )
    )
    return Reach.FURTHER_ALONG if further else None


def affects(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    summary: str,
    description: str,
    route: str,
    operators: Collection[str],
    station: str,
    trains: Collection[Train],
) -> Reach | None:
    """Where planned work by operators, with its summary, HTML description and
    route text, affects station, whose trains these are; None where it does not.
    At the station, it names it other than in directions for other travel, or a
    stretch across it. With no trains seen there yet, naming it is all there is to
    go on."""
    run_by = {
        operator: [train for train in trains if train.operator == operator]
        for operator in {train.operator for train in trains} & set(operators)
    }
    if trains and not run_by:
        return None
    sentences = (sentence for sentence, _ in _about_trains(description))
    if any(_mentions(text, station) for text in (summary, *sentences)):
        return Reach.AT_STATION
    found = {
        _reach_by(summary, description, route, station, run) for run in run_by.values()
    }
    return next((reach for reach in Reach if reach in found), None)
