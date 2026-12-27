import time

import pandas as pd

from depot_gui.groups import (Group, GroupStore, apply_groups, collapsed_members,
                              group_label, present, sinks)


def rows(*records) -> pd.DataFrame:
    return pd.DataFrame(list(records), columns=["key", "type", "name", "refs", "epoch"])


def node(key, x=0, y=0, loaded=1):
    return {"data": {"id": key, "type": key.split(":")[0], "color": "#000", "loaded": loaded},
            "position": {"x": x, "y": y}}


def edge(source, target):
    return {"data": {"id": f"{source}->{target}", "source": source, "target": target}}


# kredo: two raw files feeding the final shape, which feeds the asset
NOW = time.time()
ROWS = rows(
    ["t:kredo_raw", "t", "kredo_raw", [], NOW - 60],
    ["t:kredo_ifobs", "t", "kredo_ifobs", [], NOW - 60],
    ["t:kredo", "t", "kredo", ["t:kredo_raw", "t:kredo_ifobs"], NOW - 3600],
    ["a:all", "a", "all", ["t:kredo"], NOW],
)
NODES = lambda: [node("t:kredo_raw", 0, 0), node("t:kredo_ifobs", 0, 100),
                 node("t:kredo", 200, 50), node("a:all", 400, 50)]
EDGES = lambda: [edge("t:kredo_raw", "t:kredo"), edge("t:kredo_ifobs", "t:kredo"), edge("t:kredo", "a:all")]
KREDO = ["t:kredo_raw", "t:kredo_ifobs", "t:kredo"]


# --- the store ---

def test_a_new_group_is_collapsed_and_survives_a_reread(tmp_path):
    store = GroupStore(tmp_path / "groups.json")
    group = store.create("Kredo", KREDO)
    again = GroupStore(tmp_path / "groups.json").all()[group.id]
    assert (again.name, again.members, again.collapsed) == ("Kredo", KREDO, True)


def test_a_group_of_one_is_refused(tmp_path):
    store = GroupStore(tmp_path / "groups.json")
    try:
        store.create("lonely", ["t:kredo"])
    except ValueError:
        return
    raise AssertionError("a group of one was accepted")


def test_a_dataset_moves_to_its_new_group_and_an_emptied_group_goes(tmp_path):
    store = GroupStore(tmp_path / "groups.json")
    first = store.create("raws", ["t:kredo_raw", "t:kredo_ifobs"])
    second = store.create("kredo", KREDO)
    groups = store.all()
    assert first.id not in groups  # both its members left it
    assert groups[second.id].members == KREDO


def test_expanding_and_ungrouping(tmp_path):
    store = GroupStore(tmp_path / "groups.json")
    gid = store.create("Kredo", KREDO).id
    store.set_collapsed(gid, False)
    assert store.all()[gid].collapsed is False
    store.remove(gid)
    assert store.all() == {}


def test_a_damaged_file_reads_as_no_groups(tmp_path):
    (tmp_path / "groups.json").write_text("{not json", encoding="utf-8")
    assert GroupStore(tmp_path / "groups.json").all() == {}


# --- against the depot as it is ---

def test_a_member_that_left_the_depot_is_not_drawn():
    groups = {"group:g": Group("group:g", "Kredo", KREDO + ["t:gone"])}
    assert present(groups, ["t:kredo_raw", "t:kredo_ifobs", "t:kredo"])["group:g"].members == KREDO


def test_a_group_with_one_member_left_is_not_drawn():
    groups = {"group:g": Group("group:g", "Kredo", KREDO)}
    assert present(groups, ["t:kredo"]) == {}


def test_the_end_of_a_group_is_what_nothing_inside_depends_on():
    assert sinks(Group("group:g", "Kredo", KREDO), ROWS) == ["t:kredo"]


def test_the_label_counts_names_and_ages_by_the_oldest_end():
    label = group_label(Group("group:g", "Kredo", KREDO), ROWS)
    assert label == "3 datasets\nKredo\n1h ago"


# --- on the canvas ---

def test_a_collapsed_group_stands_in_for_its_members():
    groups = {"group:g": Group("group:g", "Kredo", KREDO, collapsed=True)}
    nodes, edges = apply_groups(ROWS, NODES(), EDGES(), groups, {})
    ids = [n["data"]["id"] for n in nodes]
    assert ids == ["a:all", "group:g"]
    # the arrows inside are gone, the one leaving the group now leaves the card
    assert [(e["data"]["source"], e["data"]["target"]) for e in edges] == [("group:g", "a:all")]


def test_a_collapsed_card_sits_where_its_members_were_unless_it_was_moved():
    groups = {"group:g": Group("group:g", "Kredo", KREDO)}
    card = lambda pos: next(n for n in apply_groups(ROWS, NODES(), EDGES(), groups, pos)[0]
                            if n["data"]["id"] == "group:g")
    assert card({})["position"] == {"x": 67, "y": 50}
    assert card({"group:g": {"x": 5, "y": 6}})["position"] == {"x": 5, "y": 6}


def test_a_collapsed_card_takes_the_colour_of_its_end():
    nodes = NODES()
    nodes[2]["data"]["color"] = "#123456"
    groups = {"group:g": Group("group:g", "Kredo", KREDO)}
    card = apply_groups(ROWS, nodes, EDGES(), groups, {})[0][-1]
    assert card["data"]["color"] == "#123456"


def test_arrows_from_two_members_to_one_target_become_one():
    groups = {"group:g": Group("group:g", "raws", ["t:kredo_raw", "t:kredo_ifobs"])}
    _, edges = apply_groups(ROWS, NODES(), EDGES(), groups, {})
    assert sorted((e["data"]["source"], e["data"]["target"]) for e in edges) == [
        ("group:g", "t:kredo"), ("t:kredo", "a:all")]


def test_an_expanded_group_is_a_frame_around_its_members():
    groups = {"group:g": Group("group:g", "Kredo", KREDO, collapsed=False)}
    nodes, edges = apply_groups(ROWS, NODES(), EDGES(), groups, {})
    by_id = {n["data"]["id"]: n for n in nodes}
    assert by_id["group:g"]["classes"] == "group-frame"
    assert [k for k, n in by_id.items() if n["data"].get("parent") == "group:g"] == KREDO
    assert len(edges) == 3  # nothing is rerouted


def test_run_events_of_hidden_members_go_to_their_card():
    groups = {"group:g": Group("group:g", "Kredo", KREDO),
              "group:h": Group("group:h", "open", ["a:all", "t:kredo"], collapsed=False)}
    assert collapsed_members(groups, ROWS["key"]) == {m: "group:g" for m in KREDO}


# --- folding moves nothing ---

from depot_gui.groups import middle


def test_a_new_group_card_goes_to_the_middle_of_its_cards():
    assert middle({"a": {"x": 0, "y": 0}, "b": {"x": 100, "y": 50}}, ["a", "b"]) == {"x": 50, "y": 25}


def test_a_card_with_a_place_of_its_own_keeps_it_and_its_members_keep_theirs():
    saved = {"t:kredo_raw": {"x": 0, "y": 0}, "group:g": {"x": 900, "y": 900}}
    nodes = NODES()
    nodes[0]["position"] = saved["t:kredo_raw"]
    folded = apply_groups(ROWS, nodes, EDGES(), {"group:g": Group("group:g", "Kredo", KREDO)}, saved)[0]
    assert next(n for n in folded if n["data"]["id"] == "group:g")["position"] == {"x": 900, "y": 900}

    nodes = NODES()
    nodes[0]["position"] = saved["t:kredo_raw"]
    unfolded = apply_groups(ROWS, nodes, EDGES(), {"group:g": Group("group:g", "Kredo", KREDO, collapsed=False)}, saved)[0]
    assert next(n for n in unfolded if n["data"]["id"] == "t:kredo_raw")["position"] == {"x": 0, "y": 0}


# --- the panel's table ---

from depot_gui.groups import members_table


def test_a_groups_table_is_the_index_cut_down_to_its_members():
    table = members_table(ROWS, Group("group:g", "raws", ["t:kredo_ifobs", "t:kredo_raw"]))
    assert table["name"].tolist() == ["kredo_raw", "kredo_ifobs"]  # the index's order
    assert "key" not in table.columns and "epoch" not in table.columns


def test_a_dashed_edge_stays_dashed_beside_a_solid_one():
    dashed = {"data": {"id": "t:kredo~>a:all", "source": "t:kredo", "target": "a:all"}, "classes": "mutates"}
    groups = {"group:g": Group("group:g", "Kredo", KREDO, True)}
    _, edges = apply_groups(ROWS, NODES(), EDGES() + [dashed], groups, {})
    assert [(e["data"]["id"], e.get("classes")) for e in edges] == [
        ("group:g->a:all", None), ("group:g~>a:all", "mutates")]
