"""口座管理アプリのPhase 0・1起動エントリーポイント。"""

from __future__ import annotations

from nicegui import ui

from app import __version__


@ui.page("/")
def phase_status_page() -> None:
    """Phase 0・1の起動確認ページを表示する。"""
    with ui.column().classes("w-full max-w-3xl mx-auto p-8 gap-4"):
        ui.label("口座管理アプリ").classes("text-3xl font-bold")
        ui.label(f"バージョン {__version__}").classes("text-sm text-gray-500")
        ui.separator()
        ui.label("Phase 0・1 DB基盤").classes("text-xl font-medium")
        ui.label(
            "開発環境、SQLAlchemyモデル、マイグレーション、"
            "seed、Repository基盤の起動確認用ページです。"
        )
        ui.label(
            "設定画面、口座管理、明細管理などの業務機能は、対象Phase外のため実装されていません。"
        ).classes("text-gray-600")


def run() -> None:
    """ローカルNiceGUIサーバーを起動する。"""
    ui.run(
        title="口座管理アプリ",
        host="127.0.0.1",
        port=8080,
        reload=False,
        show=True,
    )


if __name__ in {"__main__", "__mp_main__"}:
    run()
