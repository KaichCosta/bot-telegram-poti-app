"""Handlers de comandos, texto livre e fluxos interativos do bot do Telegram."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from src.bot.formatters import (
    format_categories_list,
    format_category_action,
    format_delete_expense,
    format_error,
    format_expense_added,
    format_help_message,
    format_limit_updated,
    format_monthly_summary,
    format_months_comparison,
    format_salary_updated,
    format_transactions_list,
    format_undo_expense,
)
from src.bot.security import authorized_only
from src.exceptions import CategoryNotFoundError, ExpenseControlError, InvalidAmountError
from src.services.budget_service import BudgetService
from src.utils.money import slugify, to_decimal

logger = logging.getLogger(__name__)

# Estados do ConversationHandler para o menu /editar
(
    EDIT_MENU,
    EDIT_SALARY,
    EDIT_LIMIT,
    EDIT_TOPIC_SELECT,
    EDIT_TOPIC_VALUE,
    NEW_TOPIC_NAME,
    NEW_TOPIC_VALUE,
) = range(7)

budget_service = BudgetService()


# -----------------------------------------------------------------------------
# Helpers de Parsing (Puros)
# -----------------------------------------------------------------------------


def parse_expense_tokens(tokens: List[str]) -> Tuple[str, str, Optional[str]]:
    """Extrai (topico, valor, observacao) a partir de tokens de texto.

    Suporta tópicos com múltiplas palavras buscando o primeiro token (após o índice 0)
    que represente um valor monetário positivo válido.
    """
    if len(tokens) < 2:
        raise ValueError("Informe o tópico e o valor. Ex: gasolina 45,50")

    for idx in range(1, len(tokens)):
        candidate = tokens[idx]
        try:
            to_decimal(candidate, allow_negative=False, allow_zero=False)
        except InvalidAmountError:
            continue

        topic = " ".join(tokens[:idx]).strip()
        description = " ".join(tokens[idx + 1 :]).strip() or None
        if topic:
            return topic, candidate, description

    raise ValueError("Não foi possível identificar um valor válido. Ex: gasolina 45,50")


def parse_new_topic_args(args: List[str]) -> Tuple[str, str, Optional[str]]:
    """Extrai (nome, valor_planejado, teto_opcional) para /topico_novo."""
    if len(args) < 2:
        raise ValueError("Uso: /topico_novo <nome> <valor> [teto_opcional]. Ex: /topico_novo Viagem 600")

    for idx in range(1, len(args)):
        try:
            to_decimal(args[idx], allow_negative=False, allow_zero=True)
        except InvalidAmountError:
            continue

        name = " ".join(args[:idx]).strip()
        planned = args[idx]
        remaining = args[idx + 1 :]
        if len(remaining) > 1:
            raise ValueError("Parâmetros em excesso. Uso: /topico_novo <nome> <valor> [teto_opcional]")
        monthly_limit = remaining[0] if remaining else None
        if name:
            return name, planned, monthly_limit

    raise ValueError("Informe um valor numérico válido. Ex: /topico_novo Viagem 600")


def parse_edit_topic_args(args: List[str]) -> Tuple[str, str]:
    """Extrai (topico, novo_valor) para /topico_editar."""
    if len(args) < 2:
        raise ValueError("Uso: /topico_editar <topico> <novo_valor>. Ex: /topico_editar gasolina 250")
    amount = args[-1]
    topic = " ".join(args[:-1]).strip()
    return topic, amount


def _find_category_in_summary(summary: Dict[str, Any], topic_input: str) -> Optional[Dict[str, Any]]:
    """Localiza uma categoria no resumo mensal pelo slug normalizado."""
    target_slug = slugify(topic_input)
    for cat in summary.get("categories", []):
        if cat["slug"] == target_slug:
            return cat
    return None


async def _reply_html(update: Update, text: str) -> None:
    """Envia resposta HTML no chat efetivo."""
    if update.effective_message is not None:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)


# -----------------------------------------------------------------------------
# Comandos Principais
# -----------------------------------------------------------------------------


@authorized_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /start e /ajuda."""
    await _reply_html(update, format_help_message())


@authorized_only
async def cmd_resumo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /resumo [YYYY-MM]."""
    month_ref = context.args[0].strip() if context.args else None
    try:
        summary = await asyncio.to_thread(budget_service.get_monthly_summary, month_ref)
        await _reply_html(update, format_monthly_summary(summary))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao gerar resumo mensal")
        await _reply_html(update, format_error("Erro interno ao gerar o resumo mensal."))


@authorized_only
async def cmd_topicos(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /topicos."""
    month_ref = context.args[0].strip() if context.args else None
    try:
        summary = await asyncio.to_thread(budget_service.get_monthly_summary, month_ref)
        await _reply_html(update, format_categories_list(summary))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao listar tópicos")
        await _reply_html(update, format_error("Erro interno ao listar os tópicos."))


async def _process_expense(
    update: Update,
    topic: str,
    amount: str,
    description: Optional[str],
) -> None:
    """Executa o registro de gasto via BudgetService e responde ao usuário."""
    try:
        result = await asyncio.to_thread(
            budget_service.add_expense,
            category_slug=topic,
            amount=amount,
            description=description,
        )
        await _reply_html(update, format_expense_added(result))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except ValueError as exc:
        await _reply_html(update, format_error(str(exc)))
    except Exception:
        logger.exception("Erro inesperado ao registrar gasto")
        await _reply_html(update, format_error("Erro interno ao registrar o gasto."))


@authorized_only
async def cmd_gasto(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /gasto <topico> <valor> [observacao]."""
    if not context.args:
        await _reply_html(
            update,
            format_error("Uso: /gasto <topico> <valor> [observacao]. Ex: /gasto gasolina 50 posto shell"),
        )
        return

    try:
        topic, amount, description = parse_expense_tokens(context.args)
    except ValueError as exc:
        await _reply_html(update, format_error(str(exc)))
        return

    await _process_expense(update, topic, amount, description)


@authorized_only
async def handle_free_text_expense(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Atalho por texto livre: <topico> <valor> [observacao]."""
    if update.effective_message is None or not update.effective_message.text:
        return

    tokens = update.effective_message.text.strip().split()
    try:
        topic, amount, description = parse_expense_tokens(tokens)
    except ValueError:
        await _reply_html(
            update,
            format_error(
                "Não entendi o lançamento. Envie no formato: gasolina 45,50 [observação] "
                "ou use /ajuda para ver os comandos."
            ),
        )
        return

    await _process_expense(update, topic, amount, description)


@authorized_only
async def cmd_salario(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /salario <valor>."""
    if not context.args:
        await _reply_html(update, format_error("Uso: /salario <valor>. Ex: /salario 2100"))
        return

    raw_amount = " ".join(context.args).strip()
    try:
        await asyncio.to_thread(budget_service.set_salary, raw_amount, None, True)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(update, format_salary_updated(summary))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao atualizar salário")
        await _reply_html(update, format_error("Erro interno ao atualizar o salário."))


@authorized_only
async def cmd_limite(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /limite <valor>."""
    if not context.args:
        await _reply_html(update, format_error("Uso: /limite <valor>. Ex: /limite 1050,50"))
        return

    raw_amount = " ".join(context.args).strip()
    try:
        await asyncio.to_thread(budget_service.set_spending_limit, raw_amount)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(update, format_limit_updated(summary))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao atualizar limite mensal")
        await _reply_html(update, format_error("Erro interno ao atualizar o limite mensal."))


@authorized_only
async def cmd_topico_novo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /topico_novo <nome> <valor> [teto_opcional]."""
    try:
        name, planned, monthly_limit = parse_new_topic_args(context.args or [])
        cat = await asyncio.to_thread(budget_service.upsert_category, name, planned, monthly_limit)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        action_label = "Tópico criado!" if cat["action"] == "created" else "Tópico atualizado!"
        await _reply_html(
            update,
            format_category_action(
                action_label,
                f"{cat['name']} ({cat['slug']}) configurado.",
                summary,
            ),
        )
    except (ExpenseControlError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ExpenseControlError) else str(exc)
        await _reply_html(update, format_error(msg))
    except Exception:
        logger.exception("Erro inesperado ao criar tópico")
        await _reply_html(update, format_error("Erro interno ao criar o tópico."))


@authorized_only
async def cmd_topico_editar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /topico_editar <topico> <novo_valor>."""
    try:
        topic_input, new_amount = parse_edit_topic_args(context.args or [])
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        existing = _find_category_in_summary(summary, topic_input)
        if not existing:
            raise CategoryNotFoundError(slugify(topic_input))

        cat = await asyncio.to_thread(
            budget_service.upsert_category,
            existing["name"],
            new_amount,
            existing["monthly_limit"],
        )
        updated_summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(
            update,
            format_category_action(
                "Tópico atualizado!",
                f"{cat['name']} atualizado com sucesso.",
                updated_summary,
            ),
        )
    except (ExpenseControlError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ExpenseControlError) else str(exc)
        await _reply_html(update, format_error(msg))
    except Exception:
        logger.exception("Erro inesperado ao editar tópico")
        await _reply_html(update, format_error("Erro interno ao editar o tópico."))


@authorized_only
async def cmd_topico_renomear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /topico_renomear <slug_atual> <novo_nome>."""
    args = context.args or []
    if len(args) < 2:
        await _reply_html(
            update,
            format_error("Uso: /topico_renomear <slug_atual> <novo_nome>. Ex: /topico_renomear gasolina Combustível"),
        )
        return

    old_slug = args[0]
    new_name = " ".join(args[1:]).strip()
    try:
        renamed = await asyncio.to_thread(budget_service.rename_category, old_slug, new_name)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(
            update,
            format_category_action(
                "Tópico renomeado!",
                f"'{renamed['old_slug']}' agora é '{renamed['name']}' ({renamed['new_slug']}).",
                summary,
            ),
        )
    except (ExpenseControlError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ExpenseControlError) else str(exc)
        await _reply_html(update, format_error(msg))
    except Exception:
        logger.exception("Erro inesperado ao renomear tópico")
        await _reply_html(update, format_error("Erro interno ao renomear o tópico."))


@authorized_only
async def cmd_topico_desativar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /topico_desativar <topico>."""
    if not context.args:
        await _reply_html(update, format_error("Uso: /topico_desativar <topico>. Ex: /topico_desativar netflix"))
        return

    topic = " ".join(context.args).strip()
    try:
        deactivated = await asyncio.to_thread(budget_service.deactivate_category, topic)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(
            update,
            format_category_action(
                "Tópico desativado!",
                f"{deactivated['name']} foi desativado mantendo o histórico.",
                summary,
            ),
        )
    except (ExpenseControlError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ExpenseControlError) else str(exc)
        await _reply_html(update, format_error(msg))
    except Exception:
        logger.exception("Erro inesperado ao desativar tópico")
        await _reply_html(update, format_error("Erro interno ao desativar o tópico."))


@authorized_only
async def cmd_desfazer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /desfazer — estorna o último lançamento do mês atual."""
    try:
        result = await asyncio.to_thread(budget_service.undo_last_expense)
        await _reply_html(update, format_undo_expense(result))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao desfazer último lançamento")
        await _reply_html(update, format_error("Erro interno ao desfazer o último lançamento."))


@authorized_only
async def cmd_extrato(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /extrato [topico] — lista os últimos 15 lançamentos do mês atual."""
    category_slug = " ".join(context.args).strip() if context.args else None
    try:
        data = await asyncio.to_thread(budget_service.get_recent_transactions, category_slug, None, 15)
        await _reply_html(update, format_transactions_list(data))
    except (ExpenseControlError, ValueError) as exc:
        msg = exc.message if isinstance(exc, ExpenseControlError) else str(exc)
        await _reply_html(update, format_error(msg))
    except Exception:
        logger.exception("Erro inesperado ao consultar extrato")
        await _reply_html(update, format_error("Erro interno ao consultar o extrato."))


@authorized_only
async def cmd_apagar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /apagar <id_lancamento> — exclui um lançamento específico por ID."""
    args = context.args or []
    if len(args) != 1:
        await _reply_html(update, format_error("Uso: /apagar <id_lancamento>. Ex: /apagar 42"))
        return

    raw_id = args[0].lstrip("#").strip()
    try:
        tx_id = int(raw_id)
        if tx_id <= 0:
            raise ValueError
    except ValueError:
        await _reply_html(update, format_error("ID inválido. Informe um número inteiro positivo. Ex: /apagar 42"))
        return

    try:
        result = await asyncio.to_thread(budget_service.delete_expense, tx_id)
        await _reply_html(update, format_delete_expense(result))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao apagar lançamento")
        await _reply_html(update, format_error("Erro interno ao apagar o lançamento."))


@authorized_only
async def cmd_comparar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handler de /comparar <mes1> <mes2> — compara planejado vs. gasto real entre dois meses."""
    args = context.args or []
    if len(args) != 2:
        await _reply_html(
            update,
            format_error("Uso: /comparar <mes1> <mes2>. Ex: /comparar 2026-11 2026-12"),
        )
        return

    try:
        comparison = await asyncio.to_thread(budget_service.compare_months, args[0], args[1])
        await _reply_html(update, format_months_comparison(comparison))
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(exc.message))
    except Exception:
        logger.exception("Erro inesperado ao comparar meses")
        await _reply_html(update, format_error("Erro interno ao comparar os meses."))


# -----------------------------------------------------------------------------
# Fluxo Interativo /editar (InlineKeyboardMarkup + ConversationHandler)
# -----------------------------------------------------------------------------


def _build_edit_menu_keyboard() -> InlineKeyboardMarkup:
    """Monta o teclado inline principal do comando /editar."""
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("💵 Alterar Salário", callback_data="edit:salary"),
                InlineKeyboardButton("🎯 Alterar Limite Mensal", callback_data="edit:limit"),
            ],
            [
                InlineKeyboardButton("✏️ Editar Tópico", callback_data="edit:topic"),
                InlineKeyboardButton("➕ Novo Tópico", callback_data="edit:new_topic"),
            ],
            [
                InlineKeyboardButton("❌ Cancelar", callback_data="edit:cancel"),
            ],
        ]
    )


@authorized_only
async def cmd_editar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Abre o menu interativo de edição rápida."""
    if update.effective_message is None:
        return ConversationHandler.END

    await update.effective_message.reply_text(
        "⚙️ <b>Edição Rápida</b>\nEscolha o que deseja alterar:",
        parse_mode=ParseMode.HTML,
        reply_markup=_build_edit_menu_keyboard(),
    )
    return EDIT_MENU


@authorized_only
async def on_edit_menu_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Processa o botão selecionado no menu /editar."""
    query = update.callback_query
    if query is None:
        return ConversationHandler.END
    await query.answer()

    action = query.data or ""
    if action == "edit:salary":
        await query.edit_message_text(
            "💵 Digite o novo valor do <b>salário</b> (ex: <code>2100</code> ou <code>2100,50</code>):\n"
            "<i>Envie /cancelar para sair.</i>",
            parse_mode=ParseMode.HTML,
        )
        return EDIT_SALARY

    if action == "edit:limit":
        await query.edit_message_text(
            "🎯 Digite o novo <b>limite mensal</b> de gastos (ex: <code>1050,00</code>):\n"
            "<i>Envie /cancelar para sair.</i>",
            parse_mode=ParseMode.HTML,
        )
        return EDIT_LIMIT

    if action == "edit:topic":
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        active_cats = [c for c in summary.get("categories", []) if c["is_active"]]
        if not active_cats:
            await query.edit_message_text("Nenhum tópico ativo encontrado. Use /topico_novo para criar.")
            return ConversationHandler.END

        buttons: List[List[InlineKeyboardButton]] = []
        row: List[InlineKeyboardButton] = []
        for cat in active_cats:
            row.append(InlineKeyboardButton(cat["name"], callback_data=f"topic:{cat['slug']}"))
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        buttons.append([InlineKeyboardButton("❌ Cancelar", callback_data="edit:cancel")])

        await query.edit_message_text(
            "✏️ Selecione o <b>tópico</b> que deseja editar:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return EDIT_TOPIC_SELECT

    if action == "edit:new_topic":
        await query.edit_message_text(
            "➕ Digite o <b>nome</b> do novo tópico (ex: <code>Viagem</code>):\n"
            "<i>Envie /cancelar para sair.</i>",
            parse_mode=ParseMode.HTML,
        )
        return NEW_TOPIC_NAME

    await query.edit_message_text("Edição cancelada.")
    return ConversationHandler.END


@authorized_only
async def on_edit_salary_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o novo valor de salário no fluxo guiado."""
    if update.effective_message is None or not update.effective_message.text:
        return EDIT_SALARY

    raw_value = update.effective_message.text.strip()
    try:
        await asyncio.to_thread(budget_service.set_salary, raw_value, None, True)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(update, format_salary_updated(summary))
        return ConversationHandler.END
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(f"{exc.message} Tente novamente ou envie /cancelar."))
        return EDIT_SALARY


@authorized_only
async def on_edit_limit_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o novo valor de limite mensal no fluxo guiado."""
    if update.effective_message is None or not update.effective_message.text:
        return EDIT_LIMIT

    raw_value = update.effective_message.text.strip()
    try:
        await asyncio.to_thread(budget_service.set_spending_limit, raw_value)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(update, format_limit_updated(summary))
        return ConversationHandler.END
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(f"{exc.message} Tente novamente ou envie /cancelar."))
        return EDIT_LIMIT


@authorized_only
async def on_edit_topic_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o tópico clicado no menu inline e pede o novo valor."""
    query = update.callback_query
    if query is None or not query.data:
        return ConversationHandler.END
    await query.answer()

    slug = query.data.replace("topic:", "", 1)
    summary = await asyncio.to_thread(budget_service.get_monthly_summary)
    cat = _find_category_in_summary(summary, slug)
    if not cat:
        await query.edit_message_text("Tópico não encontrado.")
        return ConversationHandler.END

    if context.user_data is not None:
        context.user_data["edit_topic_name"] = cat["name"]
        context.user_data["edit_topic_limit"] = cat["monthly_limit"]

    await query.edit_message_text(
        f"✏️ Editando <b>{cat['name']}</b>.\n"
        f"Digite o novo valor planejado (ex: <code>250</code>):\n"
        f"<i>Envie /cancelar para sair.</i>",
        parse_mode=ParseMode.HTML,
    )
    return EDIT_TOPIC_VALUE


@authorized_only
async def on_edit_topic_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o novo valor planejado do tópico selecionado."""
    if update.effective_message is None or not update.effective_message.text:
        return EDIT_TOPIC_VALUE

    topic_name = (context.user_data or {}).get("edit_topic_name")
    topic_limit = (context.user_data or {}).get("edit_topic_limit")
    if not topic_name:
        await _reply_html(update, format_error("Sessão expirada. Use /editar novamente."))
        return ConversationHandler.END

    raw_value = update.effective_message.text.strip()
    try:
        cat = await asyncio.to_thread(budget_service.upsert_category, topic_name, raw_value, topic_limit)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(
            update,
            format_category_action(
                "Tópico atualizado!",
                f"{cat['name']} atualizado com sucesso.",
                summary,
            ),
        )
        return ConversationHandler.END
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(f"{exc.message} Tente novamente ou envie /cancelar."))
        return EDIT_TOPIC_VALUE


@authorized_only
async def on_new_topic_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o nome do novo tópico no fluxo guiado."""
    if update.effective_message is None or not update.effective_message.text:
        return NEW_TOPIC_NAME

    name = update.effective_message.text.strip()
    try:
        slugify(name)
    except ValueError as exc:
        await _reply_html(update, format_error(f"{exc} Tente novamente ou envie /cancelar."))
        return NEW_TOPIC_NAME

    if context.user_data is not None:
        context.user_data["new_topic_name"] = name

    await _reply_html(
        update,
        f"➕ Tópico: <b>{name}</b>\n"
        f"Digite o valor planejado e, opcionalmente, o teto separados por espaço "
        f"(ex: <code>600</code> ou <code>600 650</code>):\n"
        f"<i>Envie /cancelar para sair.</i>",
    )
    return NEW_TOPIC_VALUE


@authorized_only
async def on_new_topic_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Recebe o valor planejado (e teto opcional) do novo tópico."""
    if update.effective_message is None or not update.effective_message.text:
        return NEW_TOPIC_VALUE

    topic_name = (context.user_data or {}).get("new_topic_name")
    if not topic_name:
        await _reply_html(update, format_error("Sessão expirada. Use /editar novamente."))
        return ConversationHandler.END

    parts = update.effective_message.text.strip().split()
    if len(parts) not in (1, 2):
        await _reply_html(
            update,
            format_error("Informe 1 valor (planejado) ou 2 valores (planejado e teto). Ex: 600 ou 600 650"),
        )
        return NEW_TOPIC_VALUE

    planned = parts[0]
    monthly_limit = parts[1] if len(parts) == 2 else None

    try:
        cat = await asyncio.to_thread(budget_service.upsert_category, topic_name, planned, monthly_limit)
        summary = await asyncio.to_thread(budget_service.get_monthly_summary)
        await _reply_html(
            update,
            format_category_action(
                "Tópico criado!",
                f"{cat['name']} ({cat['slug']}) adicionado com sucesso.",
                summary,
            ),
        )
        return ConversationHandler.END
    except ExpenseControlError as exc:
        await _reply_html(update, format_error(f"{exc.message} Tente novamente ou envie /cancelar."))
        return NEW_TOPIC_VALUE


@authorized_only
async def cmd_cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancela a conversa ativa do menu /editar."""
    await _reply_html(update, "Operação cancelada.")
    return ConversationHandler.END


@authorized_only
async def on_edit_cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancela via botão inline."""
    query = update.callback_query
    if query is not None:
        await query.answer()
        await query.edit_message_text("Edição cancelada.")
    return ConversationHandler.END


def build_edit_conversation_handler() -> ConversationHandler:
    """Constrói o ConversationHandler para o comando /editar."""
    return ConversationHandler(
        entry_points=[CommandHandler("editar", cmd_editar)],
        states={
            EDIT_MENU: [
                CallbackQueryHandler(on_edit_cancel_callback, pattern=r"^edit:cancel$"),
                CallbackQueryHandler(on_edit_menu_choice, pattern=r"^edit:(salary|limit|topic|new_topic)$"),
            ],
            EDIT_SALARY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_edit_salary_input),
            ],
            EDIT_LIMIT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_edit_limit_input),
            ],
            EDIT_TOPIC_SELECT: [
                CallbackQueryHandler(on_edit_cancel_callback, pattern=r"^edit:cancel$"),
                CallbackQueryHandler(on_edit_topic_selected, pattern=r"^topic:.+$"),
            ],
            EDIT_TOPIC_VALUE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_edit_topic_value),
            ],
            NEW_TOPIC_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_new_topic_name),
            ],
            NEW_TOPIC_VALUE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, on_new_topic_value),
            ],
        },
        fallbacks=[
            CommandHandler("cancelar", cmd_cancelar),
            CallbackQueryHandler(on_edit_cancel_callback, pattern=r"^edit:cancel$"),
        ],
    )


def register_handlers(application: Application) -> None:
    """Registra todos os handlers do bot na ordem correta de prioridade."""
    # ConversationHandler antes do MessageHandler genérico de texto livre
    application.add_handler(build_edit_conversation_handler())

    application.add_handler(CommandHandler(["start", "ajuda"], cmd_start))
    application.add_handler(CommandHandler("resumo", cmd_resumo))
    application.add_handler(CommandHandler("topicos", cmd_topicos))
    application.add_handler(CommandHandler("gasto", cmd_gasto))
    application.add_handler(CommandHandler("salario", cmd_salario))
    application.add_handler(CommandHandler("limite", cmd_limite))
    application.add_handler(CommandHandler("topico_novo", cmd_topico_novo))
    application.add_handler(CommandHandler("topico_editar", cmd_topico_editar))
    application.add_handler(CommandHandler("topico_renomear", cmd_topico_renomear))
    application.add_handler(CommandHandler("topico_desativar", cmd_topico_desativar))
    application.add_handler(CommandHandler("desfazer", cmd_desfazer))
    application.add_handler(CommandHandler("extrato", cmd_extrato))
    application.add_handler(CommandHandler("apagar", cmd_apagar))
    application.add_handler(CommandHandler("comparar", cmd_comparar))

    # Atalho por texto livre (sem barra)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_free_text_expense))
