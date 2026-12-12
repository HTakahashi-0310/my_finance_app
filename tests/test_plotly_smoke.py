"""plotly Pythonパッケージ無しでもNiceGUIのui.plotlyが使えることの確認(Q11)。"""

from __future__ import annotations


def test_nicegui_plotly_importable() -> None:
    from nicegui import ui

    assert hasattr(ui, "plotly")
