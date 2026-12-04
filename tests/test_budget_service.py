"""Testes automatizados com pytest para utilitários de domínio e BudgetService."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from src.exceptions import (
    CategoryAlreadyExistsError,
    CategoryNotFoundError,
    InvalidAmountError,
    InvalidMonthRefError,
)
from src.services.budget_service import BudgetService
from src.utils.money import format_brl, slugify, to_decimal, validate_month_ref


@pytest.fixture
def service() -> BudgetService:
    return BudgetService()


@pytest.fixture
def mock_db():
    conn = MagicMock()
    cursor = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn, cursor


# -----------------------------------------------------------------------------
# 1. Conversão de moeda BR, formatação e slugs
# -----------------------------------------------------------------------------


class TestMoneyUtils:
    @pytest.mark.parametrize(
        ("raw_value", "expected"),
        [
            ("1.800,00", Decimal("1800.00")),
            ("284,71", Decimal("284.71")),
            ("284.71", Decimal("284.71")),
            ("R$ 1.800,00", Decimal("1800.00")),
            ("1,234.56", Decimal("1234.56")),
            (100, Decimal("100.00")),
            (59.9, Decimal("59.90")),
        ],
    )
    def test_to_decimal_valid_br_and_numeric_formats(self, raw_value, expected):
        assert to_decimal(raw_value) == expected

    @pytest.mark.parametrize("invalid_value", ["invalido", "", "   ", "R$ ", None])
    def test_to_decimal_rejects_invalid_values(self, invalid_value):
        with pytest.raises(InvalidAmountError):
            to_decimal(invalid_value)

    def test_to_decimal_rejects_negative_and_zero_when_configured(self):
        with pytest.raises(InvalidAmountError):
            to_decimal("-50,00", allow_negative=False)
        with pytest.raises(InvalidAmountError):
            to_decimal("0,00", allow_zero=False)
        assert to_decimal("-50,00", allow_negative=True) == Decimal("-50.00")

    def test_format_brl(self):
        assert format_brl(Decimal("1800.00")) == "R$ 1.800,00"
        assert format_brl(Decimal("284.71")) == "R$ 284,71"
        assert format_brl(Decimal("-10.50")) == "R$ -10,50"
        assert format_brl(None) == "R$ 0,00"

    def test_slugify_and_month_ref(self):
        assert slugify("Prestação Carro") == "prestacao-carro"
        assert slugify("Água & Luz") == "agua-luz"
        assert validate_month_ref("2026-11") == "2026-11"
        with pytest.raises(InvalidMonthRefError):
            validate_month_ref("2026-13")


# -----------------------------------------------------------------------------
# 2. Virada de mês, saldo do limite vs. saldo do salário e alterações sem corrupção
# -----------------------------------------------------------------------------


class TestBudgetServiceCore:
    def test_new_month_inherits_default_salary_and_spending_limit(self, service, mock_db):
        conn, cursor = mock_db
        cursor.fetchone.side_effect = [
            None,
            {"default_salary": Decimal("2100.00"), "default_spending_limit": Decimal("1500.00")},
        ]
        cursor.lastrowid = 12

        plan = service.get_or_create_month_plan("2027-01", conn=conn)

        assert plan["id"] == 12
        assert plan["month_ref"] == "2027-01"
        assert plan["salary"] == Decimal("2100.00")
        assert plan["spending_limit"] == Decimal("1500.00")

    def test_new_month_falls_back_to_active_categories_sum_when_default_limit_is_null(self, service, mock_db):
        conn, cursor = mock_db
        cursor.fetchone.side_effect = [
            None,
            {"default_salary": Decimal("1800.00"), "default_spending_limit": None},
            {"total_planned": Decimal("1019.61")},
        ]
        cursor.lastrowid = 10

        plan = service.get_or_create_month_plan("2026-12", conn=conn)

        assert plan["salary"] == Decimal("1800.00")
        assert plan["spending_limit"] == Decimal("1019.61")

    def test_remaining_limit_vs_remaining_salary(self, service, mock_db):
        conn, cursor = mock_db
        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
            }
            cursor.fetchone.side_effect = [
                {
                    "id": 1,
                    "slug": "faculdade",
                    "name": "Faculdade",
                    "planned_amount": Decimal("284.71"),
                    "monthly_limit": Decimal("284.71"),
                    "is_active": 1,
                },
                {"cat_spent": Decimal("284.71")},
                {"total_month_spent": Decimal("500.00")},
            ]
            cursor.lastrowid = 77

            res = service.add_expense("faculdade", "284,71", "Mensalidade", "2026-11", conn=conn)

        assert res["monthly_plan"]["remaining_limit"] == Decimal("519.61")
        assert res["monthly_plan"]["remaining_salary"] == Decimal("1300.00")

    def test_salary_and_category_updates_preserve_existing_transactions(self, service, mock_db):
        conn, cursor = mock_db
        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "id": 1,
                "month_ref": "2026-11",
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
            }
            cursor.fetchone.return_value = {
                "id": 1,
                "month_ref": "2026-11",
                "salary": Decimal("2400.00"),
                "spending_limit": Decimal("1019.61"),
            }
            sal_res = service.set_salary("2.400,00", month_ref="2026-11", update_default=True, conn=conn)

        assert sal_res["salary"] == Decimal("2400.00")
        assert sal_res["default_updated"] is True

        # Atualiza valor planejado de categoria existente sem apagar/alterar transações
        cursor.fetchone.return_value = {
            "id": 2,
            "slug": "gasolina",
            "name": "Gasolina",
            "planned_amount": Decimal("200.00"),
            "monthly_limit": Decimal("200.00"),
            "is_active": 1,
        }
        cat_res = service.upsert_category("Gasolina", "250,00", monthly_limit="250,00", conn=conn)
        assert cat_res["action"] == "updated"
        assert cat_res["planned_amount"] == Decimal("250.00")

        # Verifica resumo mantendo transações já lançadas (ex: 120,00 já gastos)
        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("2400.00"),
                "spending_limit": Decimal("1019.61"),
            }
            cursor.fetchall.return_value = [
                {
                    "id": 2,
                    "slug": "gasolina",
                    "name": "Gasolina",
                    "planned_amount": Decimal("250.00"),
                    "monthly_limit": Decimal("250.00"),
                    "is_active": 1,
                    "total_spent": Decimal("120.00"),
                    "tx_count": 2,
                }
            ]
            summary = service.get_monthly_summary("2026-11", conn=conn)

        assert summary["salary"] == Decimal("2400.00")
        assert summary["total_spent"] == Decimal("120.00")
        assert summary["remaining_salary"] == Decimal("2280.00")
        assert summary["categories"][0]["total_spent"] == Decimal("120.00")
        assert summary["categories"][0]["remaining"] == Decimal("130.00")


# -----------------------------------------------------------------------------
# 3. Alertas 80% / 100% e Soft Delete preservando histórico
# -----------------------------------------------------------------------------


class TestAlertsAndSoftDelete:
    def test_alert_flags_80_and_100_for_category_and_month(self, service, mock_db):
        conn, cursor = mock_db
        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1000.00"),
            }

            # Cenário 80%: categoria 160/200 (80%) e mês 800/1000 (80%)
            cursor.fetchone.side_effect = [
                {
                    "id": 2,
                    "slug": "gasolina",
                    "name": "Gasolina",
                    "planned_amount": Decimal("200.00"),
                    "monthly_limit": Decimal("200.00"),
                    "is_active": 1,
                },
                {"cat_spent": Decimal("160.00")},
                {"total_month_spent": Decimal("800.00")},
            ]
            cursor.lastrowid = 101
            res_80 = service.add_expense("gasolina", "60,00", "Posto", "2026-11", conn=conn)

            assert res_80["warning_80"] is True
            assert res_80["warning_100"] is False
            assert res_80["category"]["warning_80"] is True
            assert res_80["category"]["warning_100"] is False

            # Cenário 100%: categoria 210/200 (>= 100%) e mês 1050/1000 (>= 100%)
            cursor.fetchone.side_effect = [
                {
                    "id": 2,
                    "slug": "gasolina",
                    "name": "Gasolina",
                    "planned_amount": Decimal("200.00"),
                    "monthly_limit": Decimal("200.00"),
                    "is_active": 1,
                },
                {"cat_spent": Decimal("210.00")},
                {"total_month_spent": Decimal("1050.00")},
            ]
            cursor.lastrowid = 102
            res_100 = service.add_expense("gasolina", "50,00", "Viagem", "2026-11", conn=conn)

            assert res_100["warning_80"] is True
            assert res_100["warning_100"] is True
            assert res_100["category"]["warning_80"] is True
            assert res_100["category"]["warning_100"] is True

    def test_soft_delete_preserves_historical_month_summary(self, service, mock_db):
        conn, cursor = mock_db
        cursor.fetchone.return_value = {
            "id": 6,
            "slug": "netflix",
            "name": "Netflix",
            "planned_amount": Decimal("59.90"),
            "monthly_limit": Decimal("59.90"),
            "is_active": 1,
        }
        deact = service.deactivate_category("netflix", conn=conn)
        assert deact["is_active"] == 0

        # No resumo do mês anterior (2026-11), o tópico inativo com gasto aparece preservado
        with patch.object(service, "get_or_create_month_plan") as mock_plan:
            mock_plan.return_value = {
                "salary": Decimal("1800.00"),
                "spending_limit": Decimal("1019.61"),
            }
            cursor.fetchall.return_value = [
                {
                    "id": 6,
                    "slug": "netflix",
                    "name": "Netflix",
                    "planned_amount": Decimal("59.90"),
                    "monthly_limit": Decimal("59.90"),
                    "is_active": 0,
                    "total_spent": Decimal("59.90"),
                    "tx_count": 1,
                }
            ]
            summary = service.get_monthly_summary("2026-11", conn=conn)

        assert summary["total_spent"] == Decimal("59.90")
        assert len(summary["categories"]) == 1
        assert summary["categories"][0]["slug"] == "netflix"
        assert summary["categories"][0]["is_active"] is False

    def test_rename_category_errors(self, service, mock_db):
        conn, cursor = mock_db
        cursor.fetchone.return_value = None
        with pytest.raises(CategoryNotFoundError):
            service.rename_category("slug-inexistente", "Novo Nome", conn=conn)

        cursor.fetchone.side_effect = [
            {
                "id": 1,
                "slug": "gasolina",
                "name": "Gasolina",
                "planned_amount": Decimal("200.00"),
                "monthly_limit": None,
                "is_active": 1,
            },
            {"id": 2},
        ]
        with pytest.raises(CategoryAlreadyExistsError):
            service.rename_category("gasolina", "Combustível", conn=conn)
