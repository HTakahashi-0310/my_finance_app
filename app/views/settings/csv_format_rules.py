"""列マッピングの変換ルール編集部品。

種別ごとの専用フォームを表示し、フォーム値とルールの変換は app.csv.transform_rules の
純粋関数へ委譲する。検証と保存は CsvFormatService が行う。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nicegui import ui

from app.csv.transform_rules import (
    COMMON_DATE_FORMATS,
    MAX_COMBINE_COLUMNS,
    TRANSACTION_TYPE_LABELS,
    UNKNOWN_VALUE_ERROR,
    UNKNOWN_VALUE_OPTIONS,
    TransformRuleForm,
    allowed_transform_types,
    form_to_json_text,
    form_to_rule,
    format_rule_json,
    parse_rule_json,
    rule_to_form,
    sync_form_from_json,
)
from app.models.enums import CsvAmountMode, CsvFieldName, CsvTransformType, TransactionType

_NO_TRANSFORM = ""
_TYPE_LABELS: dict[str, str] = {
    _NO_TRANSFORM: "変換なし",
    CsvTransformType.VALUE_MAP.value: "値マッピング",
    CsvTransformType.DATE_FORMAT.value: "日付形式",
    CsvTransformType.REMOVE_CHARS.value: "文字除去",
    CsvTransformType.SIGN_BY_COLUMN.value: "別列による符号判定",
    CsvTransformType.COMBINE_COLUMNS.value: "複数列の結合",
}
_TYPE_DESCRIPTIONS: dict[str, str] = {
    CsvTransformType.VALUE_MAP.value: (
        "CSVの値を別の値へ置き換えます。"
        "例: 取引区分の「入金」を INCOME、「出金」を EXPENSE にする。"
    ),
    CsvTransformType.DATE_FORMAT.value: (
        "CSVの日付の書き方を指定します。取引日の列にだけ設定できます。"
    ),
    CsvTransformType.REMOVE_CHARS.value: "値から指定した文字をすべて取り除きます。",
    CsvTransformType.SIGN_BY_COLUMN.value: (
        "金額が正の数だけで入っているCSV向けです。"
        "別の列(入出金区分など)の値で、収入か支出かを決めます。"
    ),
    CsvTransformType.COMBINE_COLUMNS.value: "摘要に、他の列の値を区切り文字でつなげて入れます。",
}
_SIGN_OUTPUT_OPTIONS = {
    TransactionType.INCOME.value: "INCOME (収入)",
    TransactionType.EXPENSE.value: "EXPENSE (支出)",
}
_TRANSACTION_TYPE_OPTIONS = dict(TRANSACTION_TYPE_LABELS)
_HINT = "text-xs text-slate-500"


@dataclass(slots=True)
class _EditorState:
    type_value: str = _NO_TRANSFORM
    date_format: str = ""
    remove_chars: str = ""
    sign_column: str = ""
    separator: str = " "
    unknown_value: str = "error"
    rows: list[list[str]] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    # 専用フォームを隠し、JSONだけで編集する(復元できないルールの逃げ道)。
    raw_mode: bool = False
    # 詳細設定のJSONをフォームへ反映できなかったため、保存時にJSONを使う。
    json_override: bool = False
    json_text: str = ""
    json_message: str = ""
    json_message_kind: str = "info"


class TransformRuleEditor:
    """変換種別の選択と、種別ごとの入力フォームを持つ編集部品。

    フォームと詳細設定のJSONは相互に同期する。保存時の検証は呼び出し側が行う。
    """

    def __init__(
        self,
        *,
        field_name: CsvFieldName,
        amount_mode: CsvAmountMode,
        rule: dict[str, Any] | None,
    ) -> None:
        self._field_name = field_name
        self._amount_mode = amount_mode
        self._state = _EditorState()
        self._json_area: Any = None
        form = rule_to_form(rule)
        if form is None:
            # 復元できないルールは、詳細設定のJSONのまま編集できるようにする。
            self._state.raw_mode = True
            self._state.json_override = True
            self._state.json_text = format_rule_json(rule)
        else:
            self._load_form(form)
            self._state.json_text = format_rule_json(rule)
        self._body: Any = None

    def build(self) -> None:
        """現在のコンテナ内へ編集部品を描画する。"""

        @ui.refreshable
        def body() -> None:
            self._render()

        self._body = body
        body()

    def set_field(self, field_name: CsvFieldName) -> None:
        """内部項目が変わったとき、選べない種別を解除して再描画する。"""
        self._field_name = field_name
        allowed = {item.value for item in allowed_transform_types(field_name, self._amount_mode)}
        if not self._state.raw_mode and self._state.type_value not in (allowed | {_NO_TRANSFORM}):
            self._state.type_value = _NO_TRANSFORM
            self._sync_json()
        self._refresh()

    def get_rule(self) -> dict[str, Any] | None:
        """入力内容からルールを生成する。変換できない入力は CsvFormatError。"""
        state = self._state
        if state.raw_mode or state.json_override:
            return parse_rule_json(state.json_text)
        return form_to_rule(self._current_form())

    # -- 内部処理 -------------------------------------------------------

    def _current_form(self) -> TransformRuleForm:
        state = self._state
        transform_type = (
            CsvTransformType(state.type_value) if state.type_value != _NO_TRANSFORM else None
        )
        return TransformRuleForm(
            transform_type=transform_type,
            date_format=state.date_format,
            remove_chars=state.remove_chars,
            sign_column=state.sign_column,
            mapping=tuple((row[0], row[1]) for row in state.rows),
            combine_columns=tuple(state.columns),
            separator=state.separator,
            unknown_value=state.unknown_value,
        )

    def _sync_json(self) -> None:
        """フォームの現在値を詳細設定のJSONへ反映する。"""
        state = self._state
        preview = form_to_json_text(self._current_form())
        state.json_text = preview.text
        state.json_override = False
        if preview.error:
            state.json_message = f"入力途中の項目はJSONに含まれません: {preview.error}"
            state.json_message_kind = "warning"
        else:
            state.json_message = ""
        if self._json_area is not None:
            self._json_area.set_value(preview.text)

    def _apply_json(self) -> None:
        """詳細設定のJSONをフォームへ反映する。反映できない場合はフォームを変更しない。"""
        state = self._state
        result = sync_form_from_json(
            state.json_text, field_name=self._field_name, amount_mode=self._amount_mode
        )
        if result.error:
            state.json_message = result.error
            state.json_message_kind = "error"
        elif result.form is None:
            state.json_override = True
            state.json_message = result.warning or ""
            state.json_message_kind = "warning"
        else:
            self._load_form(result.form)
            state.raw_mode = False
            state.json_override = False
            state.json_text = format_rule_json(result.rule)
            state.json_message = "JSONをフォームへ反映しました。"
            state.json_message_kind = "info"
        self._refresh()

    def _on_form_input(self, name: str, value: Any) -> None:
        self._set(name, value)
        self._sync_json()

    def _on_row_input(self, row: list[str], position: int, value: Any) -> None:
        row[position] = value or ""
        self._sync_json()

    def _on_column_input(self, position: int, value: Any) -> None:
        self._state.columns[position] = value or ""
        self._sync_json()

    def _load_form(self, form: TransformRuleForm) -> None:
        state = self._state
        state.type_value = form.transform_type.value if form.transform_type else _NO_TRANSFORM
        state.date_format = form.date_format
        state.remove_chars = form.remove_chars
        state.sign_column = form.sign_column
        state.separator = form.separator
        state.unknown_value = form.unknown_value
        state.rows = [[key, value] for key, value in form.mapping]
        state.columns = list(form.combine_columns)

    def _refresh(self) -> None:
        if self._body is not None:
            self._body.refresh()

    def _set(self, name: str, value: Any) -> None:
        setattr(self._state, name, "" if value is None else str(value))

    def _render(self) -> None:
        state = self._state
        if state.raw_mode:
            ui.label(
                "この変換ルールは専用フォームで表示できない形式です。"
                "下の詳細設定でJSONを直接編集してください。"
            ).classes("text-xs text-amber-700")
        else:
            self._render_form()
        self._render_detail()

    def _render_form(self) -> None:
        state = self._state
        options = {_NO_TRANSFORM: _TYPE_LABELS[_NO_TRANSFORM]}
        for item in allowed_transform_types(self._field_name, self._amount_mode):
            options[item.value] = _TYPE_LABELS[item.value]
        ui.select(
            options=options,
            value=state.type_value,
            label="変換種別",
            on_change=self._on_type_change,
        ).props("outlined").classes("w-full")
        description = _TYPE_DESCRIPTIONS.get(state.type_value)
        if description:
            ui.label(description).classes(_HINT)
        else:
            ui.label("値をそのまま使います。必要な場合だけ変換種別を選択してください。").classes(
                _HINT
            )
        if state.type_value == CsvTransformType.DATE_FORMAT.value:
            self._render_date_format()
        elif state.type_value == CsvTransformType.REMOVE_CHARS.value:
            self._render_remove_chars()
        elif state.type_value == CsvTransformType.SIGN_BY_COLUMN.value:
            self._render_sign_by_column()
        elif state.type_value == CsvTransformType.COMBINE_COLUMNS.value:
            self._render_combine_columns()
        elif state.type_value == CsvTransformType.VALUE_MAP.value:
            self._render_value_map()

    def _on_type_change(self, event: Any) -> None:
        self._state.type_value = str(event.value or _NO_TRANSFORM)
        self._sync_json()
        self._refresh()

    def _render_detail(self) -> None:
        """詳細設定。フォームと同期するJSONを折りたたみで表示する。"""
        state = self._state
        with ui.expansion("詳細設定(JSON)", icon="code").props("dense").classes("w-full") as panel:
            if state.raw_mode or state.json_override or state.json_message_kind == "error":
                panel.set_value(True)
            ui.label(
                "フォームの内容が自動で反映されます。JSONを直接編集した場合は"
                "「フォームへ反映」を押してください。空欄にして保存すると変換なしになります。"
                "任意コードや式は実行されません。"
            ).classes(_HINT)
            self._json_area = (
                ui.textarea(
                    "変換ルールJSON",
                    value=state.json_text,
                    on_change=lambda event: self._set("json_text", event.value),
                )
                .props("outlined autogrow")
                .classes("w-full font-mono")
            )
            if state.json_message:
                color = {
                    "error": "text-red-600",
                    "warning": "text-amber-700",
                }.get(state.json_message_kind, "text-slate-600")
                ui.label(state.json_message).classes(f"text-xs {color}")
            ui.button("フォームへ反映", icon="sync", on_click=self._apply_json).props(
                "flat dense no-caps"
            )

    def _render_unknown_value(self) -> None:
        ui.select(
            options=UNKNOWN_VALUE_OPTIONS,
            value=self._state.unknown_value
            if self._state.unknown_value in UNKNOWN_VALUE_OPTIONS
            else UNKNOWN_VALUE_ERROR,
            label="対応表にない値の扱い",
            on_change=lambda event: self._on_form_input("unknown_value", event.value),
        ).props("outlined dense").classes("w-64")
        ui.label(
            "対応表にないCSVの値が出たときの動作です。現在は「エラーにする」のみ選べます。"
            "勝手な区分へ変換することはありません。"
        ).classes(_HINT)

    def _render_date_format(self) -> None:
        options = list(COMMON_DATE_FORMATS)
        if self._state.date_format and self._state.date_format not in options:
            options.append(self._state.date_format)
        ui.select(
            options=options,
            value=self._state.date_format or None,
            label="日付の書式",
            with_input=True,
            new_value_mode="add-unique",
            on_change=lambda event: self._on_form_input("date_format", event.value),
        ).props("outlined").classes("w-full")
        ui.label(
            "CSVの日付が 2024/01/31 なら %Y/%m/%d、20240131 なら %Y%m%d。"
            "候補にない書式は直接入力できます(%Y=年4桁、%m=月、%d=日)。"
        ).classes(_HINT)

    def _render_remove_chars(self) -> None:
        ui.input(
            "除去する文字",
            value=self._state.remove_chars,
            placeholder="例: 円 または ¥円",
            on_change=lambda event: self._on_form_input("remove_chars", event.value),
        ).props("outlined").classes("w-full")
        ui.label(
            "入力した文字がすべて取り除かれます。例: 「円」と入力すると 1000円 が 1000 になります。"
            "桁区切りと通貨記号はフォーマットの金額設定で除去されるため、ここには入力不要です。"
        ).classes(_HINT)

    def _render_sign_by_column(self) -> None:
        ui.input(
            "区分を読む列",
            value=self._state.sign_column,
            placeholder="例: 入出金区分",
            on_change=lambda event: self._on_form_input("sign_column", event.value),
        ).props("outlined").classes("w-full")
        ui.label(
            "収入か支出かが書かれている列の名前です。ヘッダーなしのCSVでは列番号で指定します。"
            "金額の列自身は指定できません。"
        ).classes(_HINT)
        self._render_mapping_table(
            "CSVの値と取引区分の対応",
            _SIGN_OUTPUT_OPTIONS,
            "例: 入金 → INCOME、出金 → EXPENSE。前後の空白を除いた完全一致で照合します。"
            "対応表にない値はエラーになります。振替(TRANSFER)はここでは指定できません。",
        )

    def _render_value_map(self) -> None:
        is_type_field = self._field_name is CsvFieldName.TRANSACTION_TYPE
        self._render_mapping_table(
            "値の対応表",
            _TRANSACTION_TYPE_OPTIONS if is_type_field else None,
            "CSVの値と、置き換え後の値を登録します。"
            "取引区分の列では INCOME / EXPENSE / TRANSFER のいずれかを指定します。",
        )

    def _render_mapping_table(
        self,
        title: str,
        output_options: dict[str, str] | None,
        hint: str,
    ) -> None:
        rows = self._state.rows
        ui.label(title).classes("text-sm font-bold text-slate-700")
        ui.label(hint).classes(_HINT)
        for index, row in enumerate(rows):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.input(
                    "CSVの値",
                    value=row[0],
                    on_change=lambda event, target=row: self._on_row_input(target, 0, event.value),
                ).props("outlined dense").classes("flex-1")
                ui.label("→").classes("text-slate-500")
                if output_options is not None:
                    ui.select(
                        options=output_options,
                        value=row[1] or None,
                        label="出力値",
                        on_change=lambda event, target=row: self._on_row_input(
                            target, 1, event.value
                        ),
                    ).props("outlined dense").classes("flex-1")
                else:
                    ui.input(
                        "出力値",
                        value=row[1],
                        on_change=lambda event, target=row: self._on_row_input(
                            target, 1, event.value
                        ),
                    ).props("outlined dense").classes("flex-1")
                ui.button(
                    icon="delete",
                    on_click=lambda _event, position=index: self._remove_row(position),
                ).props("flat dense round color=negative")
        ui.button("行を追加", icon="add", on_click=self._add_row).props("flat dense no-caps")
        self._render_unknown_value()

    def _add_row(self) -> None:
        self._state.rows.append(["", ""])
        self._sync_json()
        self._refresh()

    def _remove_row(self, position: int) -> None:
        del self._state.rows[position]
        self._sync_json()
        self._refresh()

    def _render_combine_columns(self) -> None:
        columns = self._state.columns
        ui.label("追加でつなげる列").classes("text-sm font-bold text-slate-700")
        ui.label(
            f"この列の値の後ろに、ここで指定した列の値を順につなげます({MAX_COMBINE_COLUMNS}列まで)。"
            "例: 「摘要2」を追加し区切りを「 」にすると「振込 山田」になります。"
        ).classes(_HINT)
        for index, name in enumerate(columns):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.input(
                    f"追加する列 {index + 1}",
                    value=name,
                    placeholder="例: 摘要2",
                    on_change=lambda event, position=index: self._on_column_input(
                        position, event.value
                    ),
                ).props("outlined dense").classes("flex-1")
                ui.button(
                    icon="delete",
                    on_click=lambda _event, position=index: self._remove_column(position),
                ).props("flat dense round color=negative")
        if len(columns) < MAX_COMBINE_COLUMNS:
            ui.button("列を追加", icon="add", on_click=self._add_column).props("flat dense no-caps")
        ui.input(
            "区切り文字",
            value=self._state.separator,
            placeholder="例: 半角スペース",
            on_change=lambda event: self._on_form_input("separator", event.value),
        ).props("outlined dense maxlength=5").classes("w-48")
        ui.label(
            "つなげるときに間へ入れる文字です(5文字まで)。空欄ならそのまま連結します。"
        ).classes(_HINT)

    def _add_column(self) -> None:
        self._state.columns.append("")
        self._sync_json()
        self._refresh()

    def _remove_column(self, position: int) -> None:
        del self._state.columns[position]
        self._sync_json()
        self._refresh()
