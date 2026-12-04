"""Ponto de entrada da aplicação do Bot do Telegram."""

from __future__ import annotations

import logging
import sys

from telegram.ext import ApplicationBuilder

from src.bot.handlers import register_handlers
from src.config import config


def configure_logging() -> None:
    """Configura o logging padrão da aplicação."""
    logging.basicConfig(
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        level=logging.INFO,
    )
    # Reduz verbosidade de polling HTTP do httpx
    logging.getLogger("httpx").setLevel(logging.WARNING)


def main() -> None:
    """Inicializa e executa o bot em modo polling."""
    configure_logging()
    logger = logging.getLogger(__name__)

    token = config.telegram.token
    if not token:
        logger.error("TELEGRAM_BOT_TOKEN não configurado no arquivo .env.")
        sys.exit(1)

    if not config.telegram.allowed_chat_ids:
        logger.warning(
            "ALLOWED_CHAT_IDS está vazio! Todas as mensagens serão bloqueadas por segurança."
        )

    application = ApplicationBuilder().token(token).build()
    register_handlers(application)

    logger.info(
        "Bot iniciado (env=%s, chat_ids_autorizados=%s). Aguardando mensagens...",
        config.env,
        config.telegram.allowed_chat_ids,
    )
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
