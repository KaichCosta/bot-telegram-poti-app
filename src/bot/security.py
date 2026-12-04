"""Controles de segurança e autorização de acesso ao bot do Telegram."""

from __future__ import annotations

import logging
from functools import wraps
from typing import Any, Callable, Coroutine, TypeVar

from telegram import Update
from telegram.ext import ContextTypes

from src.config import config

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Coroutine[Any, Any, Any]])


def authorized_only(func: F) -> F:
    """Decorator que restringe o handler apenas aos chat IDs em ALLOWED_CHAT_IDS.

    Qualquer tentativa de outro chat é ignorada silenciosamente com registro em log.
    """

    @wraps(func)
    async def wrapper(
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        chat = update.effective_chat
        user = update.effective_user
        allowed_ids = config.telegram.allowed_chat_ids

        if chat is None or chat.id not in allowed_ids:
            chat_id = chat.id if chat else None
            username = user.username if user else None
            user_id = user.id if user else None
            logger.warning(
                "Tentativa de acesso não autorizada ignorada: chat_id=%s user_id=%s username=%s",
                chat_id,
                user_id,
                username,
            )
            return None

        return await func(update, context, *args, **kwargs)

    return wrapper  # type: ignore[return-value]
