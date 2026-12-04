"""Testes unitários para a camada do bot (config, segurança, parsing, formatadores e estorno)."""

import unittest
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

from src.bot.formatters import (
    format_delete_expense,
    format_expense_added,
    format_monthly_summary,
    format_months_comparison,
    format_transactions_list,
    format_undo_expense,
)
from src.bot.handlers import (
    parse_edit_topic_args,
    parse_expense_tokens,
    parse_new_topic_args,
)
from src.bot.security import authorized_only
from src.config import _parse_allowed_chat_ids
from src.exceptions import NoTransactionsToUndoError, TransactionNotFoundError
from src.services.budget_service import BudgetService


class TestTelegramConfig(unittest.TestCase):
    def test_parse_allowed_chat_ids(self):
        self.assertEqual(_parse_allowed_chat_ids("123456, 789012 ,"), [123456, 789012])
        self.assertEqual(_parse_allowed_chat_ids(""), [])
        with self.assertRaises(ValueError):
            _parse_allowed_chat_ids("123,abc")


class TestSecurityDecorator(unittest.IsolatedAsyncioTestCase):
    async def test_authorized_only_blocks_unauthorized_chat(self):
        called = False

        @authorized_only
        async def dummy_handler(update, context):
            nonlocal called
            called = True
            return "ok"

        update = MagicMock()
        update.effective_chat.id = 999999
        update.effective_user.id = 999999
        update.effective_user.username = "intruso"
        context = MagicMock()

        with patch("src.bot.security.config") as mock_cfg:
            mock_cfg.telegram.allowed_chat_ids = [111111]
            res = await dummy_handler(update, context)

        self.assertIsNone(res)
        self.assertFalse(called)

    async def test_authorized_only_allows_valid_chat(self):
        @authorized_only
        async def dummy_handler(update, context):
            return "ok"

        update = MagicMock()
        update.effective_chat.id = 111111
        context = MagicMock()

        with patch("src.bot.security.config") as mock_cfg:
            mock_cfg.telegram.allowed_chat_ids = [111111]
            res = await dummy_handler(update, context)

        self.assertEqual(res, "ok")


class TestParsersAndFormatters(unittest.TestCase):
    def test_parse_expense_tokens(self):
        self.assertEqual(
            parse_expense_tokens(["gasolina", "45,50"]),
            ("gasolina", "45,50", None),
        )
        self.assertEqual(
            parse_expense_tokens(["gasolina", "50", "posto", "shell"]),
            ("gasolina", "50", "posto shell"),
        )
        self.assertEqual(
            parse_expense_tokens(["prestacao", "carro", "600"]),
            ("prestacao carro", "600", None),
        )
        with self.assertRaises(ValueError):
            parse_expense_tokens(["oi", "tudo", "bem"])

    def test_parse_new_topic_args(self):
        self.assertEqual(
            parse_new_topic_args(["Carro", "600"]),
            ("Carro", "600", None),
        )
        self.assertEqual(
            parse_new_topic_args(["Prestação", "Carro", "600", "650"]),
            ("Prestação Carro", "600", "650"),
        )

    def test_parse_edit_topic_args(self):
        self.assertEqual(
            parse_edit_topic_args(["gasolina", "250"]),
            ("gasolina", "250"),
        )

    def test_format_monthly_summary_and_alerts(self):
        summary = {
            "month_ref": "2026-11",
            "salary": Decimal("1800.00"),
            "spending_limit": Decimal("1019.61"),
            "total_spent": Decimal("500.00"),
            "remaining_limit": Decimal("519.61"),
            "remaining_salary": Decimal("1300.00"),
            "warning_80": False,
            "warning_100": False,
            "categories": [
                {
                    "name": "Gasolina",
                    "slug": "gasolina",
                    "effective_limit": Decimal("200.00"),
                    "total_spent": Decimal("100.00"),
                    "remaining": Decimal("100.00"),
                    "usage_pct": Decimal("50.00"),
                    "is_active": True,
                }
            ],
        }
        text = format_monthly_summary(summary)
        self.assertIn("Salário do mês:", text)
        self.assertIn("Limite de gastos:", text)
        self.assertIn("Total gasto:", text)
        self.assertIn("Saldo do limite:", text)
        self.assertIn("Saldo real do salário:", text)
        self.assertIn("Gasolina", text)

        expense_result = {
            "amount": Decimal("180.00"),
            "description": "Posto Shell",
            "warning_80": True,
            "warning_100": False,
            "category": {
                "name": "Gasolina",
                "total_spent": Decimal("180.00"),
                "effective_limit": Decimal("200.00"),
                "remaining": Decimal("20.00"),
                "warning_80": True,
                "warning_100": False,
            },
            "monthly_plan": {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
                "total_spent": Decimal("900.00"),
                "remaining_limit": Decimal("119.61"),
                "remaining_salary": Decimal("900.00"),
            },
        }
        exp_text = format_expense_added(expense_result)
        self.assertIn("ALERTA 80%", exp_text)
        self.assertIn("Posto Shell", exp_text)

        undo_text = format_undo_expense(
            {
                "undone_transaction": {
                    "category_name": "Gasolina",
                    "amount": Decimal("50.00"),
                    "description": "Posto",
                },
                "monthly_plan": expense_result["monthly_plan"],
            }
        )
        self.assertIn("Último lançamento estornado!", undo_text)


class TestUndoLastExpense(unittest.TestCase):
    def test_undo_last_expense_success(self):
        service = BudgetService()
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
            }
            mock_cursor.fetchone.side_effect = [
                {
                    "id": 42,
                    "amount": Decimal("50.00"),
                    "description": "Posto",
                    "created_at": None,
                    "category_id": 2,
                    "category_slug": "gasolina",
                    "category_name": "Gasolina",
                },
                {"total_month_spent": Decimal("200.00")},
            ]
            res = service.undo_last_expense(month_ref="2026-11", conn=mock_conn)

        self.assertEqual(res["undone_transaction"]["id"], 42)
        self.assertEqual(res["monthly_plan"]["total_spent"], Decimal("200.00"))
        self.assertEqual(res["monthly_plan"]["remaining_salary"], Decimal("1600.00"))

    def test_undo_last_expense_empty(self):
        service = BudgetService()
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
            }
            mock_cursor.fetchone.return_value = None
            with self.assertRaises(NoTransactionsToUndoError):
                service.undo_last_expense(month_ref="2026-11", conn=mock_conn)


class TestExtratoApagarComparar(unittest.TestCase):
    def test_get_recent_transactions_and_formatter(self):
        service = BudgetService()
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {"salary": Decimal("1800.00"), "spending_limit": Decimal("1019.61")}
            mock_cursor.fetchall.return_value = [
                {
                    "id": 15,
                    "amount": Decimal("45.50"),
                    "description": "Posto Shell",
                    "created_at": None,
                    "category_id": 2,
                    "category_slug": "gasolina",
                    "category_name": "Gasolina",
                }
            ]
            data = service.get_recent_transactions(month_ref="2026-11", conn=mock_conn)

        self.assertEqual(len(data["transactions"]), 1)
        self.assertEqual(data["transactions"][0]["id"], 15)
        text = format_transactions_list(data)
        self.assertIn("#15", text)
        self.assertIn("Gasolina", text)
        self.assertIn("45,50", text)

    def test_delete_expense_success_and_not_found(self):
        service = BudgetService()
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_conn.cursor.return_value.__enter__.return_value = mock_cursor

        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {"salary": Decimal("1800.00"), "spending_limit": Decimal("1019.61")}
            mock_cursor.fetchone.side_effect = [
                {
                    "id": 15,
                    "month_ref": "2026-11",
                    "amount": Decimal("45.50"),
                    "description": "Posto Shell",
                    "category_id": 2,
                    "category_slug": "gasolina",
                    "category_name": "Gasolina",
                },
                {"total_month_spent": Decimal("100.00")},
            ]
            res = service.delete_expense(15, conn=mock_conn)

        self.assertEqual(res["deleted_transaction"]["id"], 15)
        self.assertEqual(res["monthly_plan"]["total_spent"], Decimal("100.00"))
        text = format_delete_expense(res)
        self.assertIn("Lançamento #15 apagado!", text)

        mock_cursor.fetchone.side_effect = [None]
        with self.assertRaises(TransactionNotFoundError):
            service.delete_expense(999, conn=mock_conn)

    def test_compare_months_and_formatter(self):
        service = BudgetService()
        mock_conn = MagicMock()

        s1 = {
            "month_ref": "2026-11",
            "salary": Decimal("1800.00"),
            "spending_limit": Decimal("1019.61"),
            "total_spent": Decimal("500.00"),
            "remaining_limit": Decimal("519.61"),
            "remaining_salary": Decimal("1300.00"),
            "categories": [
                {
                    "slug": "gasolina",
                    "name": "Gasolina",
                    "effective_limit": Decimal("200.00"),
                    "total_spent": Decimal("150.00"),
                }
            ],
        }
        s2 = {
            "month_ref": "2026-12",
            "salary": Decimal("1800.00"),
            "spending_limit": Decimal("1019.61"),
            "total_spent": Decimal("620.00"),
            "remaining_limit": Decimal("399.61"),
            "remaining_salary": Decimal("1180.00"),
            "categories": [
                {
                    "slug": "gasolina",
                    "name": "Gasolina",
                    "effective_limit": Decimal("200.00"),
                    "total_spent": Decimal("210.00"),
                }
            ],
        }

        with patch.object(service, "get_monthly_summary", side_effect=[s1, s2]):
            comp = service.compare_months("2026-11", "2026-12", conn=mock_conn)

        self.assertEqual(comp["diff_total_spent"], Decimal("120.00"))
        self.assertEqual(comp["categories"][0]["diff_spent"], Decimal("60.00"))
        text = format_months_comparison(comp)
        self.assertIn("2026-11 vs 2026-12", text)
        self.assertIn("Gasolina", text)


if __name__ == "__main__":
    unittest.main()
