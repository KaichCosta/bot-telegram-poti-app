"""Formatadores de mensagens HTML para o Telegram."""

from __future__ import annotations

import html
from decimal import Decimal
from typing import Any, Dict, List

from src.utils.money import format_brl


def _esc(value: Any) -> str:
    """Escapa texto dinâmico para uso seguro com ParseMode.HTML."""
    return html.escape(str(value))


def _format_alert_badges(
    warning_80: bool,
    warning_100: bool,
    scope_label: str,
) -> str:
    """Gera texto de alerta caso o gasto atinja >= 80% ou >= 100%."""
    if warning_100:
        return f"🚨 <b>ALERTA 100%:</b> {scope_label} atingiu ou ultrapassou o limite!"
    if warning_80:
        return f"⚠️ <b>ALERTA 80%:</b> {scope_label} já consumiu 80% ou mais do limite."
    return ""


def _format_plan_overview_lines(
    salary: Decimal,
    spending_limit: Decimal,
    total_spent: Decimal,
    remaining_limit: Decimal,
    remaining_salary: Decimal,
) -> List[str]:
    """Monta o bloco padrão com os 5 indicadores financeiros do mês."""
    return [
        f"💵 <b>Salário do mês:</b> {_esc(format_brl(salary))}",
        f"🎯 <b>Limite de gastos:</b> {_esc(format_brl(spending_limit))}",
        f"💸 <b>Total gasto:</b> {_esc(format_brl(total_spent))}",
        f"📊 <b>Saldo do limite:</b> {_esc(format_brl(remaining_limit))}",
        f"💰 <b>Saldo real do salário:</b> {_esc(format_brl(remaining_salary))}",
    ]


def format_help_message() -> str:
    """Retorna a lista completa de comandos e atalhos com exemplos."""
    return "\n".join(
        [
            "🤖 <b>Controle de Gastos Mensais</b>",
            "",
            "Você pode registrar gastos direto por texto livre ou usar os comandos abaixo:",
            "",
            "⚡ <b>Atalho rápido (sem barra):</b>",
            "• <code>gasolina 45,50</code>",
            "• <code>merenda 18 lanche da tarde</code>",
            "",
            "📌 <b>Lançamentos e Resumo:</b>",
            "• /gasto <code>&lt;topico&gt; &lt;valor&gt; [obs]</code> — Ex: <code>/gasto gasolina 50 posto shell</code>",
            "• /resumo <code>[YYYY-MM]</code> — Ex: <code>/resumo</code> ou <code>/resumo 2026-11</code>",
            "• /extrato <code>[topico]</code> — Lista os últimos 15 lançamentos do mês",
            "• /comparar <code>&lt;mes1&gt; &lt;mes2&gt;</code> — Ex: <code>/comparar 2026-11 2026-12</code>",
            "• /topicos — Lista tópicos ativos, planejado, gasto e saldo",
            "• /desfazer — Estorna o último lançamento do mês atual",
            "• /apagar <code>&lt;id&gt;</code> — Apaga um lançamento específico pelo ID",
            "",
            "⚙️ <b>Planejamento e Tópicos:</b>",
            "• /editar — Abre menu interativo com botões",
            "• /salario <code>&lt;valor&gt;</code> — Ex: <code>/salario 2100</code>",
            "• /limite <code>&lt;valor&gt;</code> — Ex: <code>/limite 1619,61</code>",
            "• /topico_novo <code>&lt;nome&gt; &lt;valor&gt; [teto]</code> — Ex: <code>/topico_novo Carro 600</code>",
            "• /topico_editar <code>&lt;topico&gt; &lt;novo_valor&gt;</code> — Ex: <code>/topico_editar gasolina 250</code>",
            "• /topico_renomear <code>&lt;slug_atual&gt; &lt;novo_nome&gt;</code> — Ex: <code>/topico_renomear gasolina combustivel</code>",
            "• /topico_desativar <code>&lt;topico&gt;</code> — Ex: <code>/topico_desativar netflix</code>",
            "• /ajuda — Mostra esta mensagem",
        ]
    )


def format_monthly_summary(summary: Dict[str, Any]) -> str:
    """Formata o resumo completo do mês com indicadores e lista de tópicos."""
    lines: List[str] = [
        f"📅 <b>Resumo de {_esc(summary['month_ref'])}</b>",
        "",
        *_format_plan_overview_lines(
            salary=summary["salary"],
            spending_limit=summary["spending_limit"],
            total_spent=summary["total_spent"],
            remaining_limit=summary["remaining_limit"],
            remaining_salary=summary["remaining_salary"],
        ),
    ]

    month_alert = _format_alert_badges(
        warning_80=summary["warning_80"],
        warning_100=summary["warning_100"],
        scope_label="o limite mensal",
    )
    if month_alert:
        lines.extend(["", month_alert])

    lines.extend(["", "📂 <b>Tópicos:</b>"])
    categories = summary.get("categories", [])
    if not categories:
        lines.append("• <i>Nenhum tópico cadastrado.</i>")
    else:
        for cat in categories:
            status_tag = "" if cat["is_active"] else " <i>(inativo)</i>"
            lines.append(
                f"• <b>{_esc(cat['name'])}</b>{status_tag}: "
                f"{_esc(format_brl(cat['total_spent']))} / {_esc(format_brl(cat['effective_limit']))} "
                f"(falta {_esc(format_brl(cat['remaining']))} · {cat['usage_pct']}%)"
            )

    return "\n".join(lines)


def format_categories_list(summary: Dict[str, Any]) -> str:
    """Formata a listagem de tópicos ativos no mês com planejado, gasto e saldo."""
    active_categories = [c for c in summary.get("categories", []) if c["is_active"]]

    lines: List[str] = [
        f"📂 <b>Tópicos Ativos ({_esc(summary['month_ref'])})</b>",
        "",
    ]

    if not active_categories:
        lines.append("<i>Nenhum tópico ativo encontrado. Use /topico_novo para criar.</i>")
    else:
        for cat in active_categories:
            lines.append(
                f"• <b>{_esc(cat['name'])}</b> (<code>{_esc(cat['slug'])}</code>)\n"
                f"  Planejado: {_esc(format_brl(cat['effective_limit']))} | "
                f"Gasto: {_esc(format_brl(cat['total_spent']))} | "
                f"Falta: <b>{_esc(format_brl(cat['remaining']))}</b>"
            )

    lines.extend(
        [
            "",
            *_format_plan_overview_lines(
                salary=summary["salary"],
                spending_limit=summary["spending_limit"],
                total_spent=summary["total_spent"],
                remaining_limit=summary["remaining_limit"],
                remaining_salary=summary["remaining_salary"],
            ),
        ]
    )

    return "\n".join(lines)


def format_expense_added(result: Dict[str, Any]) -> str:
    """Formata a confirmação de lançamento de gasto com alertas de tópico e mês."""
    cat = result["category"]
    plan = result["monthly_plan"]

    lines: List[str] = [
        f"✅ <b>Gasto registrado em {_esc(cat['name'])}</b>",
        f"🧾 <b>Valor:</b> {_esc(format_brl(result['amount']))}",
    ]
    if result.get("description"):
        lines.append(f"📝 <b>Obs:</b> {_esc(result['description'])}")

    lines.extend(
        [
            "",
            f"📌 <b>Tópico ({_esc(cat['name'])}):</b> "
            f"{_esc(format_brl(cat['total_spent']))} / {_esc(format_brl(cat['effective_limit']))} "
            f"(falta {_esc(format_brl(cat['remaining']))})",
            "",
            *_format_plan_overview_lines(
                salary=plan["salary"],
                spending_limit=plan["spending_limit"],
                total_spent=plan["total_spent"],
                remaining_limit=plan["remaining_limit"],
                remaining_salary=plan["remaining_salary"],
            ),
        ]
    )

    alerts: List[str] = []
    cat_alert = _format_alert_badges(
        warning_80=cat["warning_80"],
        warning_100=cat["warning_100"],
        scope_label=f"o tópico {_esc(cat['name'])}",
    )
    if cat_alert:
        alerts.append(cat_alert)

    month_alert = _format_alert_badges(
        warning_80=result["warning_80"],
        warning_100=result["warning_100"],
        scope_label="o limite mensal",
    )
    if month_alert:
        alerts.append(month_alert)

    if alerts:
        lines.extend(["", *alerts])

    return "\n".join(lines)


def format_salary_updated(summary: Dict[str, Any]) -> str:
    """Formata a confirmação de atualização do salário com o resumo do mês."""
    return "\n".join(
        [
            "✅ <b>Salário atualizado!</b>",
            f"O salário de <b>{_esc(summary['month_ref'])}</b> e o padrão para os próximos meses foram atualizados.",
            "",
            format_monthly_summary(summary),
        ]
    )


def format_limit_updated(summary: Dict[str, Any]) -> str:
    """Formata a confirmação de atualização do limite mensal com o resumo."""
    return "\n".join(
        [
            "✅ <b>Limite mensal atualizado!</b>",
            "",
            format_monthly_summary(summary),
        ]
    )


def format_undo_expense(result: Dict[str, Any]) -> str:
    """Formata a confirmação de estorno do último lançamento."""
    tx = result["undone_transaction"]
    plan = result["monthly_plan"]

    lines: List[str] = [
        "↩️ <b>Último lançamento estornado!</b>",
        f"📂 <b>Tópico:</b> {_esc(tx['category_name'])}",
        f"🧾 <b>Valor removido:</b> {_esc(format_brl(tx['amount']))}",
    ]
    if tx.get("description"):
        lines.append(f"📝 <b>Obs:</b> {_esc(tx['description'])}")

    lines.extend(
        [
            "",
            *_format_plan_overview_lines(
                salary=plan["salary"],
                spending_limit=plan["spending_limit"],
                total_spent=plan["total_spent"],
                remaining_limit=plan["remaining_limit"],
                remaining_salary=plan["remaining_salary"],
            ),
        ]
    )
    return "\n".join(lines)


def format_category_action(title: str, detail: str, summary: Dict[str, Any]) -> str:
    """Formata ações de criação, edição, renomeação ou desativação de tópicos."""
    return "\n".join(
        [
            f"✅ <b>{_esc(title)}</b>",
            _esc(detail),
            "",
            format_monthly_summary(summary),
        ]
    )


def format_error(message: str) -> str:
    """Formata mensagens de erro de domínio ou uso inválido."""
    return f"❌ <b>Erro:</b> {_esc(message)}"


def format_transactions_list(data: Dict[str, Any]) -> str:
    """Formata o extrato com os últimos lançamentos do mês."""
    month_ref = data["month_ref"]
    cat_filter = data.get("category_filter")
    transactions = data.get("transactions", [])

    header = f"📄 <b>Extrato de {_esc(month_ref)}</b>"
    if cat_filter:
        header += f" — <i>{_esc(cat_filter['name'])}</i>"

    lines: List[str] = [header, ""]
    if not transactions:
        lines.append("<i>Nenhum lançamento encontrado neste período.</i>")
        return "\n".join(lines)

    for tx in transactions:
        dt = tx.get("created_at")
        date_str = dt.strftime("%d/%m %H:%M") if hasattr(dt, "strftime") else "--/--"
        desc_part = f" — {_esc(tx['description'])}" if tx.get("description") else ""
        lines.append(
            f"• <code>#{tx['id']}</code> | {date_str} | <b>{_esc(tx['category_name'])}</b>: "
            f"{_esc(format_brl(tx['amount']))}{desc_part}"
        )

    lines.extend(["", "<i>Use /apagar &lt;id&gt; para excluir um lançamento específico.</i>"])
    return "\n".join(lines)


def format_delete_expense(result: Dict[str, Any]) -> str:
    """Formata a confirmação de exclusão de lançamento por ID."""
    tx = result["deleted_transaction"]
    plan = result["monthly_plan"]

    lines: List[str] = [
        f"🗑️ <b>Lançamento #{tx['id']} apagado!</b>",
        f"📂 <b>Tópico:</b> {_esc(tx['category_name'])}",
        f"🧾 <b>Valor removido:</b> {_esc(format_brl(tx['amount']))}",
    ]
    if tx.get("description"):
        lines.append(f"📝 <b>Obs:</b> {_esc(tx['description'])}")

    lines.extend(
        [
            "",
            *_format_plan_overview_lines(
                salary=plan["salary"],
                spending_limit=plan["spending_limit"],
                total_spent=plan["total_spent"],
                remaining_limit=plan["remaining_limit"],
                remaining_salary=plan["remaining_salary"],
            ),
        ]
    )
    return "\n".join(lines)


def format_months_comparison(comparison: Dict[str, Any]) -> str:
    """Formata o comparativo planejado vs. gasto real entre dois meses."""
    m1 = comparison["month_1"]
    m2 = comparison["month_2"]
    diff_total = comparison["diff_total_spent"]
    diff_sign = "+" if diff_total > Decimal("0.00") else ""

    lines: List[str] = [
        f"📊 <b>Comparativo: {_esc(m1['month_ref'])} vs {_esc(m2['month_ref'])}</b>",
        "",
        f"• <b>{_esc(m1['month_ref'])}:</b> Gasto {_esc(format_brl(m1['total_spent']))} "
        f"(Limite {_esc(format_brl(m1['spending_limit']))} | Salário {_esc(format_brl(m1['salary']))})",
        f"• <b>{_esc(m2['month_ref'])}:</b> Gasto {_esc(format_brl(m2['total_spent']))} "
        f"(Limite {_esc(format_brl(m2['spending_limit']))} | Salário {_esc(format_brl(m2['salary']))})",
        f"• <b>Variação total:</b> {diff_sign}{_esc(format_brl(diff_total))}",
        "",
        "📂 <b>Por tópico (Planejado / Real):</b>",
    ]

    categories = comparison.get("categories", [])
    if not categories:
        lines.append("<i>Nenhum tópico encontrado para comparação.</i>")
    else:
        for cat in categories:
            d = cat["diff_spent"]
            sign = "+" if d > Decimal("0.00") else ""
            lines.append(
                f"• <b>{_esc(cat['name'])}</b>\n"
                f"  {_esc(m1['month_ref'])}: {_esc(format_brl(cat['spent_1']))} / {_esc(format_brl(cat['planned_1']))}\n"
                f"  {_esc(m2['month_ref'])}: {_esc(format_brl(cat['spent_2']))} / {_esc(format_brl(cat['planned_2']))} "
                f"({sign}{_esc(format_brl(d))})"
            )

    return "\n".join(lines)
