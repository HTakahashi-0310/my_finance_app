"""Serviceメソッドの操作ログ(成功・失敗)を共通化するデコレータ。

設計書 11.1 のCRUD成功・失敗ログ用。出力するのは操作名・対象ID・例外クラス名だけで、
金額・memo・名称・例外メッセージ(入力値を含み得る)は出力しない。
例外は握りつぶさず再送出する。想定外例外のスタックトレースは呼び出し側(View)の
``report_exception`` が記録するため、ここでは二重に出さない。
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any, ParamSpec, TypeVar

from app.exceptions import ApplicationError
from app.logger import get_logger

P = ParamSpec("P")
R = TypeVar("R")


def audited(
    logger_name: str,
    operation: str,
    *,
    id_param: str | None = None,
    log_success: bool = True,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """操作の成功・失敗をログへ記録する。

    id_param: 対象IDを持つ引数名("data.account_id" のような属性指定も可)。
        省略時は戻り値の ``id`` 属性を使う。
    log_success: False なら失敗のみ記録する(成功ログを個別に出しているメソッド用)。
    """

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        signature = inspect.signature(func)

        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            logger = get_logger(logger_name)
            target = _target_id(signature, id_param, args, kwargs)
            try:
                result = func(*args, **kwargs)
            except ApplicationError as error:
                logger.warning("%s: 失敗 id=%s reason=%s", operation, target, type(error).__name__)
                raise
            except Exception as error:
                logger.error(
                    "%s: 想定外のエラー id=%s reason=%s", operation, target, type(error).__name__
                )
                raise
            if log_success:
                shown = target if target is not None else getattr(result, "id", None)
                logger.info("%s: 成功 id=%s", operation, shown)
            return result

        return wrapper

    return decorator


def _target_id(
    signature: inspect.Signature,
    id_param: str | None,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> Any:
    if id_param is None:
        return None
    try:
        arguments = signature.bind(*args, **kwargs).arguments
    except TypeError:
        return None
    name, _, attribute = id_param.partition(".")
    value = arguments.get(name)
    return getattr(value, attribute, None) if attribute else value
