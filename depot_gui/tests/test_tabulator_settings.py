"""Apply reads the order of the cards back from the browser, by DOM id.

nicegui 4 renamed those ids (``c12`` became ``ng-12``), and a pattern spelled
out in the dialog stopped matching: grouping was silently dropped on Apply.
So the ids here come from nicegui itself.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from nicegui import Client, ui
from nicegui.page import page

from depot_gui.components.tabulator_settings import TabulatorPageSettings


def test_a_card_dragged_to_group_by_is_applied():
    tab = MagicMock()
    tab.get_raw_config.return_value = ([], {"shop": {}, "sales": {}})

    with Client(page("")), patch.object(ui, "run_javascript"), patch.object(ui, "add_head_html"):
        dialog = TabulatorPageSettings(tab, MagicMock())
        dialog.open()
        shop, sales = (
            box.parent_slot.parent.parent_slot.parent.html_id  # checkbox -> row -> card
            for box in dialog._content_row.descendants() if isinstance(box, ui.checkbox)
        )
        browser = AsyncMock(return_value={"gb": [shop], "cols": [sales]})
        with patch.object(ui, "run_javascript", browser):
            asyncio.run(dialog._apply())

    _, groupby, columns, _ = tab.apply_settings.call_args.args
    assert (groupby, columns) == (["shop"], ["sales"])
