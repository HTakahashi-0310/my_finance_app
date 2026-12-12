"""カテゴリセレクタコンポーネント。

選択肢の生成は NiceGUI に依存しない純粋関数 `build_category_options` が担う。
取引区分(INCOME / EXPENSE)に一致する有効なカテゴリだけを選択肢とし、編集中の
既存データが参照する無効カテゴリのみ `current_category_id` で追加できる。
TRANSFER はカテゴリなし(category_id = NULL)のため選択肢は空になる。
階層は「親 > 子」の形で併記し、親の display_order、子の display_order の順に並べる。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from nicegui import ui

from app.models.enums import CategoryType, TransactionType
from app.schemas.master import CategoryRead

INACTIVE_SUFFIX = "（無効）"
HIERARCHY_SEPARATOR = " > "
MAX_DEPTH = 10

_SortKey = tuple[tuple[int, str, int], ...]


def _ancestor_chain(category: CategoryRead, by_id: dict[int, CategoryRead]) -> list[CategoryRead]:
    """根から自身までのカテゴリ列を返す。循環・過深階層はそこで打ち切る。"""
    chain = [category]
    seen = {category.id}
    current = category
    while current.parent_id is not None and len(chain) < MAX_DEPTH:
        parent = by_id.get(current.parent_id)
        if parent is None or parent.id in seen:
            break
        chain.append(parent)
        seen.add(parent.id)
        current = parent
    chain.reverse()
    return chain


def build_category_options(
    categories: Iterable[CategoryRead],
    transaction_type: TransactionType | str | None,
    *,
    current_category_id: int | None = None,
) -> dict[int, str]:
    """カテゴリIDからラベルへの選択肢を階層の表示順で返す。

    - INCOME / EXPENSE: 同じ区分の有効カテゴリのみ。`current_category_id` に一致する
      カテゴリは無効でも(区分が一致する限り)「（無効）」付きで含める。
    - TRANSFER / None / 不明な区分: 空。
    - 親が無効でも子が有効なら子を含め、ラベルには親名を併記する(親名に無効表示は付けない)。
    """
    if transaction_type not in (TransactionType.INCOME, TransactionType.EXPENSE):
        return {}
    category_type = CategoryType(str(transaction_type))
    all_categories = list(categories)
    by_id = {c.id: c for c in all_categories}

    entries: list[tuple[_SortKey, int, str]] = []
    for category in all_categories:
        if category.type != category_type:
            continue
        if not (category.is_active or category.id == current_category_id):
            continue
        chain = _ancestor_chain(category, by_id)
        label = HIERARCHY_SEPARATOR.join(c.name for c in chain)
        if not category.is_active:
            label += INACTIVE_SUFFIX
        key: _SortKey = tuple((c.display_order, c.name, c.id) for c in chain)
        entries.append((key, category.id, label))
    entries.sort(key=lambda entry: entry[0])
    return {category_id: label for _, category_id, label in entries}


class CategorySelector:
    """取引区分に応じてカテゴリを選ぶセレクタ(ui.select のラッパ)。

    カテゴリは必須ではない(transactions.category_id は NULL 可)ため、クリアして
    「未分類」にできる。TRANSFER のときは入力欄を無効化し値を未選択にする。
    """

    def __init__(
        self,
        categories: Iterable[CategoryRead],
        transaction_type: TransactionType | str | None,
        label: str = "カテゴリ",
        *,
        value: int | None = None,
        current_category_id: int | None = None,
        on_change: Callable[[int | None], None] | None = None,
    ) -> None:
        self._categories = list(categories)
        self._transaction_type = transaction_type
        self._current_category_id = current_category_id
        options = build_category_options(
            self._categories,
            transaction_type,
            current_category_id=current_category_id,
        )
        self.select = ui.select(
            options,
            label=label,
            value=value if value in options else None,
            with_input=True,
            clearable=True,
        )
        self.select.set_enabled(self._is_selectable(transaction_type))
        if on_change is not None:
            self.select.on_value_change(lambda event: on_change(event.value))

    @staticmethod
    def _is_selectable(transaction_type: TransactionType | str | None) -> bool:
        return transaction_type in (TransactionType.INCOME, TransactionType.EXPENSE)

    def get_value(self) -> int | None:
        """選択中のカテゴリIDを返す。未選択(未分類・振替)は None。"""
        value = self.select.value
        return int(value) if value is not None else None

    def set_value(self, value: int | None) -> None:
        self.select.value = value

    def _refresh(self) -> None:
        options = build_category_options(
            self._categories,
            self._transaction_type,
            current_category_id=self._current_category_id,
        )
        self.select.set_options(
            options, value=self.select.value if self.select.value in options else None
        )
        self.select.set_enabled(self._is_selectable(self._transaction_type))

    def set_transaction_type(
        self,
        transaction_type: TransactionType | str | None,
        *,
        current_category_id: int | None = None,
    ) -> None:
        """取引区分を変更し選択肢を作り直す。値が選択肢から外れたら未選択に戻す。"""
        self._transaction_type = transaction_type
        if current_category_id is not None:
            self._current_category_id = current_category_id
        self._refresh()

    def set_categories(
        self,
        categories: Iterable[CategoryRead],
        *,
        current_category_id: int | None = None,
    ) -> None:
        """カテゴリ一覧を差し替える。選択中の値が選択肢から外れた場合は未選択に戻す。"""
        self._categories = list(categories)
        self._current_category_id = current_category_id
        self._refresh()

    def set_enabled(self, enabled: bool) -> None:
        """入力可否を設定する。TRANSFER のときは常に無効のままにする。"""
        self.select.set_enabled(enabled and self._is_selectable(self._transaction_type))
