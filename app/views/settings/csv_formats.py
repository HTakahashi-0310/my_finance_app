"""CSVフォーマット管理画面。"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from nicegui import ui

from app.database import SessionLocal
from app.exceptions import ApplicationError
from app.layout import app_layout
from app.models.enums import (
    CsvAmountMode,
    CsvFieldName,
    CsvNegativeFormat,
    CsvQuotingMode,
    CsvTransformType,
)
from app.schemas.csv_format import (
    CsvFormatColumnCreate,
    CsvFormatColumnRead,
    CsvFormatColumnUpdate,
    CsvFormatCreate,
    CsvFormatRead,
    CsvFormatUpdate,
)
from app.services.csv_format_service import CsvFormatService
from app.views.settings.csv_preview import open_csv_preview_dialog

_ENCODING_OPTIONS = {
    "CP932": "CP932 (Windows / Shift_JIS)",
    "UTF-8": "UTF-8",
    "UTF-8-SIG": "UTF-8 (BOM付き)",
}

_DELIMITER_OPTIONS = {
    ",": "カンマ ( , )",
    "\t": "タブ",
    ";": "セミコロン ( ; )",
}

_COMMON_FIELD_OPTIONS = {
    CsvFieldName.TRANSACTION_DATE.value: "取引日 (transaction_date)",
    CsvFieldName.MEMO.value: "摘要 (memo)",
    CsvFieldName.TRANSACTION_TYPE.value: "取引区分 (transaction_type)",
    CsvFieldName.BALANCE.value: "残高 (balance)",
    CsvFieldName.CURRENCY.value: "通貨 (currency)",
}
_QUOTING_OPTIONS = {
    CsvQuotingMode.MINIMAL.value: "必要な列のみ囲む (MINIMAL)",
    CsvQuotingMode.ALL.value: "すべての列を囲む (ALL)",
    CsvQuotingMode.NONE.value: "囲みなし (NONE)",
}
_AMOUNT_MODE_OPTIONS = {
    CsvAmountMode.SIGNED_SINGLE.value: "単一金額列 (SIGNED_SINGLE)",
    CsvAmountMode.DEBIT_CREDIT.value: "支出・収入2列 (DEBIT_CREDIT)",
}
_NEGATIVE_FORMAT_OPTIONS = {
    CsvNegativeFormat.LEADING_MINUS.value: "先頭マイナス: -100",
    CsvNegativeFormat.TRAILING_MINUS.value: "末尾マイナス: 100-",
    CsvNegativeFormat.PARENTHESES.value: "括弧: (100)",
}


def field_options(amount_mode: CsvAmountMode) -> dict[str, str]:
    options = dict(_COMMON_FIELD_OPTIONS)
    if amount_mode is CsvAmountMode.SIGNED_SINGLE:
        options[CsvFieldName.AMOUNT.value] = "金額 (amount)"
    else:
        options[CsvFieldName.DEBIT_AMOUNT.value] = "支出金額 (debit_amount)"
        options[CsvFieldName.CREDIT_AMOUNT.value] = "収入金額 (credit_amount)"
    return options


_TRANSFORM_OPTIONS = {
    "": "変換なし",
    CsvTransformType.VALUE_MAP.value: "値マッピング",
    CsvTransformType.DATE_FORMAT.value: "日付形式",
    CsvTransformType.REMOVE_CHARS.value: "文字除去",
    CsvTransformType.SIGN_BY_COLUMN.value: "別列による符号判定",
    CsvTransformType.COMBINE_COLUMNS.value: "複数列の結合",
}


def register_csv_format_page() -> None:
    """CSVフォーマット管理のページルートを登録する。"""

    @ui.page(
        "/settings/csv-formats",
        title="CSVフォーマット管理 | 口座管理アプリ",
        language="ja",
    )
    def csv_format_page() -> None:
        service = CsvFormatService(SessionLocal)
        include_inactive = {"value": False}

        def notify_error(error: ApplicationError) -> None:
            ui.notify(str(error), type="negative", position="top")

        def header_row_value(value: float | int | None) -> int:
            if value is None:
                return 0
            return int(value)

        def open_form(entity: CsvFormatRead | None = None) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[900px] max-w-[96vw] p-6 gap-5"):
                ui.label(
                    "CSVフォーマットの編集" if entity else "CSVフォーマットの新規登録"
                ).classes("text-xl font-bold")
                name_input = (
                    ui.input(
                        "名称",
                        value=entity.name if entity else "",
                        placeholder="例: 銀行A 入出金明細",
                    )
                    .props("outlined autofocus maxlength=150")
                    .classes("w-full")
                )
                description_input = (
                    ui.textarea(
                        "説明",
                        value=(entity.description or "") if entity else "",
                        placeholder="対象となる銀行や明細の種類など",
                    )
                    .props("outlined autogrow")
                    .classes("w-full")
                )

                ui.label("基本・CSV構文設定").classes("text-base font-bold text-slate-700")
                with ui.grid(columns=3).classes("w-full gap-4 max-md:grid-cols-1"):
                    encoding_select = (
                        ui.select(
                            options=_ENCODING_OPTIONS,
                            value=entity.encoding if entity else "CP932",
                            label="文字コード",
                        )
                        .props("outlined")
                        .classes("w-full")
                    )
                    delimiter_select = (
                        ui.select(
                            options=_DELIMITER_OPTIONS,
                            value=entity.delimiter if entity else ",",
                            label="区切り文字",
                        )
                        .props("outlined")
                        .classes("w-full")
                    )
                    header_row_input = (
                        ui.number(
                            "ヘッダー行番号",
                            value=entity.header_row_no if entity else 0,
                            min=0,
                            step=1,
                        )
                        .props("outlined")
                        .classes("w-full")
                    )
                with ui.grid(columns=3).classes("w-full gap-4 max-md:grid-cols-1"):
                    quoting_select = (
                        ui.select(
                            options=_QUOTING_OPTIONS,
                            value=(
                                entity.quoting_mode.value
                                if entity
                                else CsvQuotingMode.MINIMAL.value
                            ),
                            label="囲み方法",
                        )
                        .props("outlined")
                        .classes("w-full")
                    )
                    quote_char_input = (
                        ui.input(
                            "囲み文字",
                            value=(entity.quote_char or "") if entity else '"',
                            placeholder="囲みなしは空欄",
                        )
                        .props("outlined maxlength=1")
                        .classes("w-full")
                    )
                    escape_char_input = (
                        ui.input(
                            "エスケープ文字",
                            value=(entity.escape_char or "") if entity else "",
                            placeholder="未使用は空欄",
                        )
                        .props("outlined maxlength=1")
                        .classes("w-full")
                    )
                skip_space_checkbox = ui.checkbox(
                    "区切り文字直後の空白を無視する",
                    value=entity.skip_initial_space if entity else False,
                )
                ui.label(
                    "囲みなしを選ぶ場合は囲み文字を空欄にしてください。区切り・囲み・エスケープには異なる文字を指定します。"
                ).classes("text-xs text-slate-500")

                ui.separator()
                ui.label("金額正規化設定").classes("text-base font-bold text-slate-700")
                amount_mode_select = (
                    ui.select(
                        options=_AMOUNT_MODE_OPTIONS,
                        value=(
                            entity.amount_mode.value
                            if entity
                            else CsvAmountMode.SIGNED_SINGLE.value
                        ),
                        label="金額列方式",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                with ui.grid(columns=3).classes("w-full gap-4 max-md:grid-cols-1"):
                    thousands_input = (
                        ui.input(
                            "桁区切り文字",
                            value=(entity.thousands_separator or "") if entity else ",",
                            placeholder="使用しない場合は空欄",
                        )
                        .props("outlined maxlength=1")
                        .classes("w-full")
                    )
                    decimal_input = (
                        ui.input(
                            "小数点記号",
                            value=entity.decimal_separator if entity else ".",
                        )
                        .props("outlined maxlength=1")
                        .classes("w-full")
                    )
                    negative_select = (
                        ui.select(
                            options=_NEGATIVE_FORMAT_OPTIONS,
                            value=(
                                entity.negative_format.value
                                if entity
                                else CsvNegativeFormat.LEADING_MINUS.value
                            ),
                            label="負数表現",
                        )
                        .props("outlined")
                        .classes("w-full")
                    )
                currency_input = (
                    ui.input(
                        "除去する通貨記号",
                        value=", ".join(entity.currency_symbols) if entity else "",
                        placeholder="例: ¥, ￥, JPY (カンマ区切り)",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                ui.label(
                    "単一金額列では amount、"
                    "支出・収入2列では debit_amount と credit_amount を列設定で指定します。"
                ).classes("text-xs text-slate-500")

                def save() -> None:
                    try:
                        quoting_mode = CsvQuotingMode(str(quoting_select.value))
                        quote_char = quote_char_input.value or None
                        if quoting_mode is CsvQuotingMode.NONE:
                            quote_char = None
                        name = str(name_input.value or "")
                        description = (
                            str(description_input.value) if description_input.value else None
                        )
                        header_row_no = header_row_value(header_row_input.value)
                        delimiter = str(delimiter_select.value or "")
                        encoding = str(encoding_select.value or "")
                        escape_char = (
                            str(escape_char_input.value) if escape_char_input.value else None
                        )
                        skip_initial_space = bool(skip_space_checkbox.value)
                        amount_mode = CsvAmountMode(str(amount_mode_select.value))
                        thousands_separator = (
                            str(thousands_input.value) if thousands_input.value else None
                        )
                        decimal_separator = str(decimal_input.value or "")
                        currency_symbols = tuple(
                            str(item).strip()
                            for item in str(currency_input.value or "").split(",")
                            if str(item).strip()
                        )
                        negative_format = CsvNegativeFormat(str(negative_select.value))

                        if entity is None:
                            service.create_format(
                                CsvFormatCreate(
                                    name=name,
                                    description=description,
                                    header_row_no=header_row_no,
                                    delimiter=delimiter,
                                    encoding=encoding,
                                    quote_char=quote_char,
                                    quoting_mode=quoting_mode,
                                    escape_char=escape_char,
                                    skip_initial_space=skip_initial_space,
                                    amount_mode=amount_mode,
                                    thousands_separator=thousands_separator,
                                    decimal_separator=decimal_separator,
                                    currency_symbols=currency_symbols,
                                    negative_format=negative_format,
                                )
                            )
                            message = "CSVフォーマットを登録しました。"
                        else:
                            service.update_format(
                                entity.id,
                                CsvFormatUpdate(
                                    name=name,
                                    description=description,
                                    header_row_no=header_row_no,
                                    delimiter=delimiter,
                                    encoding=encoding,
                                    quote_char=quote_char,
                                    quoting_mode=quoting_mode,
                                    escape_char=escape_char,
                                    skip_initial_space=skip_initial_space,
                                    amount_mode=amount_mode,
                                    thousands_separator=thousands_separator,
                                    decimal_separator=decimal_separator,
                                    currency_symbols=currency_symbols,
                                    negative_format=negative_format,
                                ),
                            )
                            message = "CSVフォーマットを更新しました。"
                    except (ValueError, ApplicationError) as error:
                        if isinstance(error, ApplicationError):
                            notify_error(error)
                        else:
                            ui.notify(str(error), type="negative", position="top")
                        return
                    dialog.close()
                    ui.notify(message, type="positive", position="top")
                    format_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("保存", icon="save", on_click=save).props("no-caps")
            dialog.open()

        def open_status_confirmation(entity: CsvFormatRead) -> None:
            activating = not entity.is_active
            action_label = "再有効化" if activating else "無効化"
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[480px] max-w-[90vw] p-6 gap-4"):
                ui.label(f"CSVフォーマットを{action_label}").classes("text-xl font-bold")
                ui.label(f"「{entity.name}」を{action_label}しますか?")
                if not activating:
                    ui.label("無効化後はCSVインポート時の通常選択肢に表示されません。").classes(
                        "text-sm text-amber-700"
                    )

                def change_status() -> None:
                    try:
                        operation: Callable[[int], CsvFormatRead]
                        operation = (
                            service.activate_format if activating else service.deactivate_format
                        )
                        operation(entity.id)
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(
                        f"CSVフォーマットを{action_label}しました。",
                        type="positive",
                        position="top",
                    )
                    format_list.refresh()

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    button = ui.button(action_label, on_click=change_status).props("no-caps")
                    button.classes("bg-green-600" if activating else "bg-amber-600")
            dialog.open()

        def transform_rule_text(rule: dict[str, Any] | None) -> str:
            if rule is None:
                return ""
            return json.dumps(rule, ensure_ascii=False, indent=2, sort_keys=True)

        def parse_transform_rule(
            transform_type: str,
            rule_text: str,
        ) -> dict[str, Any] | None:
            if transform_type == "":
                return None
            stripped = rule_text.strip()
            if not stripped:
                return {"type": transform_type}
            parsed = json.loads(stripped)
            if not isinstance(parsed, dict):
                raise ValueError("変換ルールはJSONオブジェクトで入力してください。")
            parsed["type"] = transform_type
            return parsed

        def open_column_form(
            csv_format_id: int,
            amount_mode: CsvAmountMode,
            entity: CsvFormatColumnRead | None = None,
        ) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[680px] max-w-[94vw] p-6 gap-5"):
                ui.label("列マッピングの編集" if entity else "列マッピングの新規登録").classes(
                    "text-xl font-bold"
                )
                column_name_input = (
                    ui.input(
                        "CSV列名",
                        value=entity.csv_column_name if entity else "",
                        placeholder="例: 取引日",
                    )
                    .props("outlined autofocus maxlength=200")
                    .classes("w-full")
                )
                field_select = (
                    ui.select(
                        options=field_options(amount_mode),
                        value=(
                            entity.field_name.value
                            if entity
                            else CsvFieldName.TRANSACTION_DATE.value
                        ),
                        label="内部項目",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                selected_transform = (
                    str(entity.transform_rule.get("type", ""))
                    if entity and entity.transform_rule
                    else ""
                )
                transform_select = (
                    ui.select(
                        options=_TRANSFORM_OPTIONS,
                        value=selected_transform,
                        label="変換種別",
                    )
                    .props("outlined")
                    .classes("w-full")
                )
                rule_input = (
                    ui.textarea(
                        "変換ルールJSON",
                        value=transform_rule_text(entity.transform_rule if entity else None),
                        placeholder='例: {"format": "%Y/%m/%d"}',
                    )
                    .props("outlined autogrow")
                    .classes("w-full font-mono")
                )
                ui.label(
                    "typeは変換種別から設定されます。任意コードや式は実行されません。"
                ).classes("text-xs text-amber-700")
                with ui.grid(columns=2).classes("w-full gap-4 max-sm:grid-cols-1"):
                    required_checkbox = ui.checkbox(
                        "必須列",
                        value=entity.is_required if entity else False,
                    )
                    sort_order_input = (
                        ui.number(
                            "表示順",
                            value=entity.sort_order if entity else 0,
                            step=1,
                        )
                        .props("outlined")
                        .classes("w-full")
                    )

                def save_column() -> None:
                    try:
                        transform_rule = parse_transform_rule(
                            str(transform_select.value or ""),
                            rule_input.value or "",
                        )
                        field_name = CsvFieldName(str(field_select.value))
                        sort_order = int(sort_order_input.value or 0)
                        if entity is None:
                            service.add_column(
                                csv_format_id,
                                CsvFormatColumnCreate(
                                    csv_column_name=column_name_input.value or "",
                                    field_name=field_name,
                                    transform_rule=transform_rule,
                                    is_required=bool(required_checkbox.value),
                                    sort_order=sort_order,
                                ),
                            )
                            message = "列マッピングを登録しました。"
                        else:
                            service.update_column(
                                entity.id,
                                CsvFormatColumnUpdate(
                                    csv_column_name=column_name_input.value or "",
                                    field_name=field_name,
                                    transform_rule=transform_rule,
                                    is_required=bool(required_checkbox.value),
                                    sort_order=sort_order,
                                ),
                            )
                            message = "列マッピングを更新しました。"
                    except json.JSONDecodeError:
                        ui.notify(
                            "変換ルールJSONの形式が不正です。",
                            type="negative",
                            position="top",
                        )
                        return
                    except ValueError as error:
                        ui.notify(str(error), type="negative", position="top")
                        return
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(message, type="positive", position="top")
                    open_mapping_dialog(csv_format_id)

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("保存", icon="save", on_click=save_column).props("no-caps")
            dialog.open()

        def open_delete_column_confirmation(
            csv_format_id: int,
            entity: CsvFormatColumnRead,
        ) -> None:
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[480px] max-w-[90vw] p-6 gap-4"):
                ui.label("列マッピングを削除").classes("text-xl font-bold")
                ui.label(f"「{entity.csv_column_name}」のマッピングを削除しますか?")
                ui.label("削除した列マッピングは元に戻せません。").classes("text-sm text-red-700")

                def delete_column() -> None:
                    try:
                        service.delete_column(entity.id)
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    dialog.close()
                    ui.notify(
                        "列マッピングを削除しました。",
                        type="positive",
                        position="top",
                    )
                    open_mapping_dialog(csv_format_id)

                with ui.row().classes("w-full justify-end gap-3"):
                    ui.button("キャンセル", on_click=dialog.close).props("flat no-caps")
                    ui.button("削除", icon="delete", on_click=delete_column).props(
                        "no-caps color=negative"
                    )
            dialog.open()

        def open_mapping_dialog(csv_format_id: int) -> None:
            try:
                csv_format = service.get_format(csv_format_id)
            except ApplicationError as error:
                notify_error(error)
                return
            dialog = ui.dialog()
            with dialog, ui.card().classes("w-[1050px] max-w-[96vw] p-6 gap-5"):
                with ui.row().classes("w-full items-start justify-between gap-4"):
                    with ui.column().classes("gap-1"):
                        ui.label(f"列マッピング: {csv_format.name}").classes("text-xl font-bold")
                        ui.label(
                            "単一金額列は取引日と金額、支出・収入2列は取引日・支出金額・収入金額が必要です。"
                        ).classes("text-xs text-slate-500")

                    def open_new_column_form() -> None:
                        dialog.close()
                        open_column_form(csv_format.id, csv_format.amount_mode)

                    with ui.row().classes("gap-2"):
                        ui.button(
                            "プレビュー",
                            icon="preview",
                            on_click=lambda: open_csv_preview_dialog(
                                csv_format,
                                notify_error=notify_error,
                            ),
                        ).props("outline no-caps")

                        ui.button(
                            "列を追加",
                            icon="add",
                            on_click=open_new_column_form,
                        ).props("no-caps").classes("bg-green-600")

                if not csv_format.columns:
                    ui.label("列マッピングが登録されていません。").classes(
                        "w-full rounded-lg bg-slate-50 p-8 text-center text-slate-500"
                    )
                else:
                    with ui.column().classes(
                        "w-full gap-0 overflow-hidden rounded-xl border border-slate-300"
                    ):
                        with ui.grid(columns="1.2fr 1.3fr 90px 1.5fr 170px").classes(
                            "w-full gap-3 bg-slate-100 px-4 py-3 text-sm font-bold"
                        ):
                            ui.label("CSV列名")
                            ui.label("内部項目")
                            ui.label("必須")
                            ui.label("変換ルール")
                            ui.label("操作")
                        for column in csv_format.columns:
                            with ui.grid(columns="1.2fr 1.3fr 90px 1.5fr 170px").classes(
                                "w-full items-center gap-3 px-4 py-3"
                            ):
                                ui.label(column.csv_column_name)
                                ui.label(column.field_name.value)
                                ui.label("必須" if column.is_required else "-")
                                ui.label(
                                    transform_rule_text(column.transform_rule) or "変換なし"
                                ).classes("text-xs whitespace-pre-wrap")
                                with ui.row().classes("gap-1"):

                                    def edit_column(
                                        selected: CsvFormatColumnRead = column,
                                    ) -> None:
                                        dialog.close()
                                        open_column_form(
                                            csv_format.id, csv_format.amount_mode, selected
                                        )

                                    ui.button(
                                        "編集",
                                        icon="edit",
                                        on_click=edit_column,
                                    ).props("flat dense no-caps")

                                    def confirm_column_deletion(
                                        selected: CsvFormatColumnRead = column,
                                    ) -> None:
                                        dialog.close()
                                        open_delete_column_confirmation(csv_format.id, selected)

                                    ui.button(
                                        "削除",
                                        icon="delete",
                                        on_click=confirm_column_deletion,
                                    ).props("flat dense no-caps").classes("text-red-700")

                def validate_required_fields() -> None:
                    try:
                        service.validate_required_fields(csv_format.id)
                    except ApplicationError as error:
                        notify_error(error)
                        return
                    ui.notify(
                        "必須内部項目が揃っています。",
                        type="positive",
                        position="top",
                    )

                with ui.row().classes("w-full justify-between gap-3"):
                    ui.button(
                        "必須項目を検証",
                        icon="fact_check",
                        on_click=validate_required_fields,
                    ).props("outline no-caps")
                    ui.button("閉じる", on_click=dialog.close).props("flat no-caps")
            dialog.open()

        @ui.refreshable
        def format_list() -> None:
            try:
                items = service.list_formats(include_inactive=include_inactive["value"])
            except ApplicationError as error:
                notify_error(error)
                ui.label("CSVフォーマットを取得できませんでした。").classes("text-sm text-red-700")
                return

            if not items:
                with ui.card().classes(
                    "w-full items-center rounded-xl border border-slate-300 p-10 shadow-none"
                ):
                    ui.icon("table_view").classes("text-5xl text-slate-300")
                    ui.label("表示できるCSVフォーマットがありません。").classes("text-slate-500")
                return

            with ui.column().classes(
                "w-full gap-0 overflow-hidden rounded-xl border border-slate-300 bg-white"
            ):
                with ui.grid(columns="1.5fr 130px 125px 110px 100px 270px").classes(
                    "w-full items-center gap-3 bg-slate-100 px-5 py-3 text-sm font-bold"
                ):
                    ui.label("名称")
                    ui.label("文字コード")
                    ui.label("区切り")
                    ui.label("金額方式")
                    ui.label("ヘッダー行")
                    ui.label("状態")
                    ui.label("操作")

                for index, item in enumerate(items):
                    row_classes = "w-full items-center gap-3 px-5 py-3"
                    if index % 2:
                        row_classes += " bg-slate-50"
                    with ui.grid(columns="1.5fr 130px 125px 110px 100px 270px").classes(
                        row_classes
                    ):
                        with ui.column().classes("gap-0"):
                            ui.label(item.name).classes(
                                "font-medium" if item.is_active else "text-slate-400"
                            )
                            if item.description:
                                ui.label(item.description).classes("text-xs text-slate-500")
                        ui.label(item.encoding)
                        ui.label(
                            "2列" if item.amount_mode is CsvAmountMode.DEBIT_CREDIT else "単一列"
                        )
                        ui.label(str(item.header_row_no))
                        ui.badge(
                            "有効" if item.is_active else "無効",
                            color="positive" if item.is_active else "grey",
                        )
                        with ui.row().classes("gap-1"):
                            ui.button(
                                "編集",
                                icon="edit",
                                on_click=lambda selected=item: open_form(selected),
                            ).props("flat dense no-caps")
                            ui.button(
                                "列設定",
                                icon="view_column",
                                on_click=lambda selected=item: open_mapping_dialog(selected.id),
                            ).props("flat dense no-caps")
                            ui.button(
                                "再有効化" if not item.is_active else "無効化",
                                icon="restore" if not item.is_active else "block",
                                on_click=lambda selected=item: open_status_confirmation(selected),
                            ).props("flat dense no-caps").classes(
                                "text-green-700" if not item.is_active else "text-amber-700"
                            )

        with app_layout(active_path="/settings/csv-formats"):
            with ui.row().classes("w-full items-start justify-between gap-4"):
                with ui.column().classes("gap-1"):
                    ui.label("CSVフォーマット管理").classes("text-2xl font-bold")
                    ui.label("銀行ごとのCSV構文、金額正規化、列マッピングを管理します。").classes(
                        "text-sm text-slate-500"
                    )
                ui.button(
                    "新規フォーマット",
                    icon="add",
                    on_click=lambda: open_form(),
                ).props("no-caps").classes("bg-green-600")

            with ui.row().classes("w-full items-center justify-between"):
                ui.label(
                    "一覧の「列設定」から列マッピング、変換ルール、必須項目を管理できます。"
                ).classes("text-xs text-slate-500")

                def toggle_inactive(event: object) -> None:
                    include_inactive["value"] = bool(getattr(event, "value", False))
                    format_list.refresh()

                ui.checkbox(
                    "無効なフォーマットも表示",
                    value=False,
                    on_change=toggle_inactive,
                )

            format_list()
