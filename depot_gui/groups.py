"""Groups of cards on the graph: several datasets drawn as one.

A group is the interface's, not the depot's. It lives in the state folder next
to the saved positions, and nothing in a dataset module knows it exists — so a
group can be made, renamed or taken apart without touching the code, and a
depot opened without the interface is exactly what it was.

Expanded, a group is a frame around its cards (a cytoscape compound node).
Collapsed, its cards are taken off the canvas and one card stands in for them:
the arrows that crossed the frame now end on that card, the arrows inside it
are gone.

Everything here is a pure function of the index table, the stored groups and
the saved positions; the page only decides when to call it.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from .catalog import _format_age
from .state import StateFile

PREFIX = "group:"


@dataclass
class Group:
    id: str  # the node id on the canvas, PREFIX included
    name: str
    members: list[str] = field(default_factory=list)
    collapsed: bool = True


class GroupStore:
    """The groups, in one json file: id → name, members, collapsed.

    A dataset belongs to one group at most. Putting it into a new group takes
    it out of the old one, and a group left with fewer than two members is
    dropped — a group of one is just that card with a frame around it.
    """

    def __init__(self, path: Path | str) -> None:
        self._file = StateFile(path)

    def all(self) -> dict[str, Group]:
        groups = {}
        for gid, raw in self._file.read().items():
            try:
                groups[gid] = Group(id=gid, name=str(raw["name"]),
                                    members=[str(m) for m in raw["members"]],
                                    collapsed=bool(raw.get("collapsed", True)))
            except (KeyError, TypeError):
                continue  # a damaged entry is dropped, not fatal
        return groups

    def create(self, name: str, members: list[str]) -> Group:
        members = list(dict.fromkeys(m for m in members if not m.startswith(PREFIX)))
        if len(members) < 2:
            raise ValueError("a group needs at least two datasets")
        groups = self.all()
        for group in groups.values():
            group.members = [m for m in group.members if m not in members]
        group = Group(id=f"{PREFIX}{uuid.uuid4().hex[:8]}", name=name.strip() or "group",
                      members=members, collapsed=True)
        groups[group.id] = group
        self._write(groups)
        return group

    def remove(self, gid: str) -> None:
        groups = self.all()
        groups.pop(gid, None)
        self._write(groups)

    def set_collapsed(self, gid: str, collapsed: bool) -> None:
        groups = self.all()
        if gid in groups:
            groups[gid].collapsed = collapsed
            self._write(groups)

    def _write(self, groups: dict[str, Group]) -> None:
        kept = {gid: {k: v for k, v in asdict(g).items() if k != "id"}
                for gid, g in groups.items() if len(g.members) >= 2}
        self._file.write(kept)


# ------------------------------------------------------------------ on canvas

def present(groups: dict[str, Group], keys) -> dict[str, Group]:
    """The groups as the current depot allows: members that no longer exist are
    left out, and a group with fewer than two left is not drawn at all."""
    keys = set(keys)
    out = {}
    for gid, group in groups.items():
        members = [m for m in group.members if m in keys]
        if len(members) >= 2:
            out[gid] = Group(id=gid, name=group.name, members=members, collapsed=group.collapsed)
    return out


def sinks(group: Group, rows: pd.DataFrame) -> list[str]:
    """The members nothing else in the group depends on: what the group is for.

    For a source file holding its raw inputs and its final shape, that is the
    final shape. Several when the group was put together from parallel things.
    """
    inside = set(group.members)
    feeding = {ref for refs in rows.loc[rows["key"].isin(inside), "refs"] for ref in refs if ref in inside}
    return [m for m in group.members if m not in feeding]


def group_label(group: Group, rows: pd.DataFrame) -> str:
    """Three lines, like a card: how many, the name, the age of its oldest end.

    The oldest, not the newest: a group is as stale as the stalest thing it
    stands for, and the newest would hide a source that stopped coming in.
    """
    ends = rows.loc[rows["key"].isin(sinks(group, rows)), "epoch"]
    epochs = [float(e) for e in ends if e]
    age = f"{_format_age(max(0.0, _now() - min(epochs)))} ago" if len(epochs) == len(ends) and epochs else "never"
    return f"{len(group.members)} datasets\n{group.name}\n{age}"


def apply_groups(
    rows: pd.DataFrame,
    nodes: list[dict],
    edges: list[dict],
    groups: dict[str, Group],
    positions: dict,
) -> tuple[list[dict], list[dict]]:
    """The canvas with the groups drawn in: frames for the expanded ones, one
    card for each collapsed one."""
    groups = present(groups, [n["data"]["id"] for n in nodes])
    by_id = {n["data"]["id"]: n for n in nodes}
    replaced: dict[str, str] = {}  # member → the collapsed group that stands for it
    extra: list[dict] = []

    for gid, group in groups.items():
        members = [by_id[m] for m in group.members]
        if not group.collapsed:
            for node in members:
                node["data"]["parent"] = gid
            extra.append({"data": {"id": gid, "label": group.name, "group": 1, "collapsed": 0,
                                   "color": "#94A3B8", "loaded": 1, "doc": "", "pipeline": ""},
                          "classes": "group-frame"})
            continue

        ends = set(sinks(group, rows))
        lead = next((n for n in members if n["data"]["id"] in ends), members[0])
        centre = positions.get(gid) or middle({n["data"]["id"]: n["position"] for n in members},
                                             group.members)
        extra.append({
            "data": {
                "id": gid,
                "label": group_label(group, rows),
                "type": lead["data"].get("type", ""),
                "color": lead["data"].get("color"),
                "loaded": 1 if any(n["data"].get("loaded") for n in members) else 0,
                "doc": "\n".join(group.members),
                "pipeline": "",
                "group": 1,
                "collapsed": 1,
            },
            "position": {"x": centre["x"], "y": centre["y"]},
            "classes": "group-card",
        })
        for member in group.members:
            replaced[member] = gid

    drawn = [n for n in nodes if n["data"]["id"] not in replaced] + extra

    seen, redrawn = set(), []
    for edge in edges:
        source = replaced.get(edge["data"]["source"], edge["data"]["source"])
        target = replaced.get(edge["data"]["target"], edge["data"]["target"])
        arrow = "~>" if edge.get("classes") == "mutates" else "->"
        line = f"{source}{arrow}{target}"
        if source == target or line in seen:
            continue  # inside one collapsed group, or a second arrow along the same line
        seen.add(line)
        redrawn.append({**edge, "data": {"id": line, "source": source, "target": target}})
    return drawn, redrawn


def middle(positions: dict, members: list[str]) -> dict | None:
    """Where a new group's card goes: the middle of its cards' saved places.

    Only once, when the group is made. After that the card has a place of its
    own, remembered like any card's, and the cards inside keep theirs — folding
    and unfolding moves nothing.
    """
    placed = [positions[m] for m in members if m in positions]
    if not placed:
        return None
    return {"x": round(sum(p["x"] for p in placed) / len(placed)),
            "y": round(sum(p["y"] for p in placed) / len(placed))}


def members_table(rows: pd.DataFrame, group: Group) -> pd.DataFrame:
    """The index, cut down to the group: one row per member, the index's own
    columns, in the index's order. What the panel shows for a selected group."""
    table = rows.loc[rows["key"].isin(group.members)]
    return table.drop(columns=[c for c in ("key", "epoch") if c in table.columns]).reset_index(drop=True)


def collapsed_members(groups: dict[str, Group], keys) -> dict[str, str]:
    """member → collapsed group, for the members that are off the canvas: a run
    event for one of them has to light up the card that stands for it."""
    return {m: gid for gid, g in present(groups, keys).items() if g.collapsed for m in g.members}


def _now() -> float:
    import time

    return time.time()
