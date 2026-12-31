#! python3  # noqa: E265

"""The route of a sequence, what the landmarks cover of it, and where the next
ones are wanted.

It imports nothing but the standard library and ``shift_math.py``, so that
StreetCam2Panoramax can copy it: both applications then place the same
milestones and say the same of each picture. The shifts themselves are those of
``shift_math.py``, which this file only describes.

Distances are counted along the route, pictures in the order of the sequence:
a loop or a way back is another stretch of it, never attached to the first
because it lies in the same street.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import shift_math  # relative: the file is copied with it

#: a milestone every that many meters along the route
MILESTONE_M = 175.0
#: a picture is framed by two landmarks no further apart along the route
FRAME_M = 200.0
#: a landmark is suggested where the heading changes more than this, measured
#: over that many meters on each side
TURN_DEG = 45.0
TURN_M = 20.0
#: a move shorter than this is the noise of a position standing still
STEP_M = 3.0
#: the route is cut by a jump or a silence longer than these
CUT_M = 50.0
CUT_S = 600.0
#: a landmark further than this from what the others say is suspect, as is one
#: twice as far as most when it is more than the pointing accuracy
SUSPECT_M = 3.0
SUSPECT_FLOOR_M = 1.0

#: what a picture gets: between two landmarks, from one side, nothing, or no
#: need of anything
FRAMED, EXTENDED, NOT_FIXED, RTK = "encadre", "prolonge", "non", "rtk"


@dataclass(frozen=True)
class Shot:
    """One picture of the route."""

    id: str
    lon: float  # as published
    lat: float
    time: float | None = None
    rtk: bool = False
    #: it carries a shift tag, and how many landmarks its tags name
    tagged: bool = False
    tag_marks: int = 0
    #: its tags say a milestone was accepted there without a landmark
    skipped: bool = False


@dataclass(frozen=True)
class Step:
    """A picture at its place along the route."""

    shot: Shot
    along: float  # meters travelled since the first picture
    section: int  # pictures of one section follow one another


@dataclass(frozen=True)
class Milestone:
    """Where a landmark is wanted."""

    number: int  # 1 for the first
    along: float
    step: Step  # the picture closest to it
    marks: tuple  # names of the landmarks which belong to it
    done: bool
    after_turn: bool = False  # suggested, the route does not require it
    passed: bool = False  # accepted without a landmark


def _place(shot: Shot) -> tuple:
    return shot.lon, shot.lat


def walk(shots: list) -> list:
    """The steps of a route from its pictures, in the order of the sequence."""
    steps: list = []
    along, section, anchor, previous = 0.0, 0, None, None
    for shot in shots:
        if previous is None:
            anchor = shot
        else:
            jump = shift_math.inverse(_place(previous), _place(shot))[0]
            silence = (
                0.0
                if shot.time is None or previous.time is None
                else abs(shot.time - previous.time)
            )
            if jump > CUT_M or silence > CUT_S:
                section, anchor = section + 1, shot  # nothing travelled counted
            else:
                moved = shift_math.inverse(_place(anchor), _place(shot))[0]
                if moved >= STEP_M:
                    along, anchor = along + moved, shot
        steps.append(Step(shot, along, section))
        previous = shot
    return steps


def sources(marks: list, position: tuple, time: float | None) -> list:
    """The landmarks a shift comes from: [before, after] in time, or [either].

    The same choices as ``shift_math.shift_at``, to be called where it gives a
    shift.
    """
    marks = shift_math.active(marks)
    if time is not None:
        timed = [
            m
            for m in marks
            if m.time is not None and abs(m.time - time) <= shift_math.REACH_S
        ]
        if timed:
            ends = []
            before = [m for m in timed if m.time <= time]
            after = [m for m in timed if m.time >= time]
            if before:
                last = max(m.time for m in before)
                ends.append(
                    [m for m in before if last - m.time <= shift_math.SAME_STOP_S]
                )
            if after:
                first = min(m.time for m in after)
                ends.append(
                    [m for m in after if m.time - first <= shift_math.SAME_STOP_S]
                )
            return ends
    return [
        [
            m
            for m in marks
            if (time is None or m.time is None)
            and shift_math.inverse(position, (m.lon, m.lat))[0] <= shift_math.REACH_M
        ]
    ]


def _apart(first, second, places: dict) -> float:
    """Meters of route between two landmarks, endless across a cut.

    :param places: {picture id: step}; a landmark measured on a picture of
        another sequence is taken in a straight line
    """
    one, other = places.get(first.picture_id), places.get(second.picture_id)
    if one is None or other is None:
        return shift_math.inverse((first.lon, first.lat), (second.lon, second.lat))[0]
    if one.section != other.section:
        return math.inf
    return abs(one.along - other.along)


def _framed(ends: list, step: Step, places: dict) -> bool:
    """Whether a landmark on each side holds a picture, close enough."""
    if len(ends) != 2:
        return False
    for first in ends[0]:
        for second in ends[1]:
            apart = _apart(first, second, places)  # read to the meter
            if first is second or apart >= FRAME_M + 0.5:
                continue
            seen = (places.get(mark.picture_id) for mark in (first, second))
            if all(one is None or one.section == step.section for one in seen):
                return True
    return False


def coverage(steps: list, marks: list) -> list:
    """What each picture of the route gets from the landmarks of its campaign.

    Without any landmark, what the tags of the pictures carry. Framed: a
    landmark on each side, at most FRAME_M apart along the route and in the
    same section as the picture. Else a shift is only extended to it.
    """
    marks = shift_math.active(marks)
    places = {step.shot.id: step for step in steps}
    states = []
    for step in steps:
        shot = step.shot
        if shot.rtk:
            state = RTK
        elif not marks:
            if not shot.tagged:
                state = NOT_FIXED
            else:
                state = FRAMED if shot.tag_marks > 1 else EXTENDED
        elif shift_math.shift_at(marks, _place(shot), shot.time) is None:
            state = NOT_FIXED
        else:
            ends = sources(marks, _place(shot), shot.time)
            state = FRAMED if _framed(ends, step, places) else EXTENDED
        states.append(state)
    return states


def runs(steps: list, states: list) -> list:
    """Stretches to draw: (state, [(lon, lat), ...]), cut where the route is."""
    found: list = []
    previous = None
    for step, state in zip(steps, states):
        place = _place(step.shot)
        if previous is None or step.section != previous.section:
            found.append((state, [place]))
        elif state != found[-1][0]:
            found[-1][1].append(place)  # no hole between two colours
            found.append((state, [place]))
        else:
            found[-1][1].append(place)
        previous = step
    return found


def sections(steps: list) -> list:
    """The steps of each uncut stretch of the route."""
    found: list = []
    for step in steps:
        if not found or step.section != found[-1][-1].section:
            found.append([])
        found[-1].append(step)
    return found


def _every(part: list) -> list:
    """The steps of a section milestones stand at: its ends and between."""
    first, last = part[0].along, part[-1].along
    found: list = []
    for index in range(int((last - first) // MILESTONE_M) + 2):
        target = min(first + index * MILESTONE_M, last)
        if found and target - found[-1].along < MILESTONE_M / 3:
            break
        found.append(min(part, key=lambda step: abs(step.along - target)))
    return found


def _at(part: list, along: float) -> Step:
    """The first step of a section that far, else its last."""
    return next((step for step in part if step.along >= along), part[-1])


def _turns(part: list) -> list:
    """The steps just past each turn of a section, the sharpest point of each."""
    found: list = []  # (change, step)
    for step in part:
        if step.along - part[0].along < TURN_M or part[-1].along - step.along < TURN_M:
            continue
        behind = next(s for s in reversed(part) if s.along <= step.along - TURN_M)
        ahead = _at(part, step.along + TURN_M)
        come = shift_math.inverse(_place(behind.shot), _place(step.shot))[1]
        go = shift_math.inverse(_place(step.shot), _place(ahead.shot))[1]
        change = abs((math.degrees(go - come) + 180.0) % 360.0 - 180.0)
        if change <= TURN_DEG:
            continue
        if found and step.along - found[-1][1].along <= 2 * TURN_M:
            if change > found[-1][0]:
                found[-1] = (change, step)
        else:
            found.append((change, step))
    return [_at(part, step.along + TURN_M) for _change, step in found]


def _wanted(steps: list) -> list:
    """[(step, after a turn)] milestones stand at, in the order of the route."""
    parts = sections(steps)
    found: list = []
    for part in parts:
        # a single stray position is no stretch of road
        if len(parts) > 1 and part[-1].along - part[0].along < MILESTONE_M / 6:
            continue
        regular = _every(part)
        found += [(step, False) for step in regular]
        for turn in _turns(part):
            if all(abs(turn.along - s.along) >= MILESTONE_M / 3 for s in regular):
                found.append((turn, True))
    if not found and steps:
        found = [(steps[0], False)]
    return sorted(found, key=lambda one: (one[0].section, one[0].along))


def milestones(steps: list, states: list, marks: list) -> list:
    """The milestones of a route and which of them still want a landmark.

    A landmark belongs to the closest one of its section. A milestone is done
    when it has one, or when its picture is framed anyway; one suggested after
    a turn only when it has one.
    """
    wanted = _wanted(steps)
    places = {step.shot.id: step for step in steps}
    state = {step.shot.id: value for step, value in zip(steps, states)}
    near: list = [[] for _ in wanted]

    def closest(where: Step) -> int | None:
        same = [i for i, one in enumerate(wanted) if one[0].section == where.section]
        if not same:
            return None
        return min(same, key=lambda i: abs(wanted[i][0].along - where.along))

    for mark in shift_math.active(marks):
        where = places.get(mark.picture_id)
        index = None if where is None else closest(where)
        if index is not None:
            near[index].append(mark.id)
    skipped = {closest(step) for step in steps if step.shot.skipped}
    found = []
    for index, ((step, turn), names) in enumerate(zip(wanted, near)):
        done = bool(names) or (not turn and state[step.shot.id] in (FRAMED, RTK))
        passed = index in skipped and not done
        found.append(
            Milestone(index + 1, step.along, step, tuple(names), done, turn, passed)
        )
    return found


def _gaps(marks: list) -> dict:
    """{position in marks of the first of a stop: gap to what the others say}."""
    found, _alone = shift_math.check(marks)
    place = {id(mark): index for index, mark in enumerate(marks)}
    return {place[id(first)]: gap for gap, first in found}


def _stop_of(marks: list, first) -> list:
    return next(
        group
        for group in shift_math.stops(marks)
        if any(mark is first for mark in group)
    )


def _without(marks: list, group: list) -> list:
    return [mark for mark in marks if all(mark is not one for one in group)]


def review(marks: list) -> list:
    """[(gap to its neighbours in meters or None, suspect)], landmark by landmark.

    A wrong landmark spoils what is said of its neighbours: the worst is found
    first, as the one without which the others agree best, and set apart before
    the rest is looked at again. Nothing is removed: the operator decides.
    """
    remaining = shift_math.active(marks)
    found: dict = {}
    while True:
        gaps = _gaps(remaining)
        if not gaps:
            break
        ordered = sorted(gaps.values())
        median = ordered[len(ordered) // 2]
        odd = [
            index
            for index, gap in gaps.items()
            if gap > SUSPECT_M or gap > max(2 * median, SUSPECT_FLOOR_M)
        ]
        if not odd:
            break

        def disagreement(index: int) -> tuple:
            left = _without(remaining, _stop_of(remaining, remaining[index]))
            return (
                sum(_gaps(left).values()),
                shift_math.summary(left)[2],
                -gaps[index],
            )

        worst = min(odd, key=disagreement)
        group = _stop_of(remaining, remaining[worst])
        for mark in group:
            found[id(mark)] = (gaps[worst], True)
        remaining = _without(remaining, group)
    for index, gap in _gaps(remaining).items():
        for mark in _stop_of(remaining, remaining[index]):
            found[id(mark)] = (gap, False)
    return [found.get(id(mark), (None, False)) for mark in marks]
