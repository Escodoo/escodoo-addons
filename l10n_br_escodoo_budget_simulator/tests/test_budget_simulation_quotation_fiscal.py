# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).


from uuid import uuid4

from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import PRODUCT_FISCAL_TYPE_SERVICE


@tagged("post_install", "-at_install")
class TestBudgetSimulationQuotationFiscal(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.fo_venda = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.company = cls.env.ref(
            "l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False
        )
        if not cls.company:
            cls.company = cls.env.company
        cls.partner = cls.env.ref(
            "l10n_br_base.res_partner_cliente1_sp", raise_if_not_found=False
        )
        if not cls.partner:
            cls.partner = cls.env["res.partner"].create({"name": "Fiscal Test Partner"})

        cls.BudgetSimulation = cls.env["budget.simulation"]
        cls.BudgetModule = cls.env["budget.module"]

        cls.module_sale = cls.BudgetModule.search([("code", "=", "sale")], limit=1)
        if not cls.module_sale:
            cls.module_sale = cls.BudgetModule.create(
                {"name": "Sales", "code": "sale", "default_hours": 10.0}
            )

        cls.hours_product = (
            cls.env["product.template"]
            .with_company(cls.company)
            .create(
                {
                    "name": "Budget Simulator Test Hours Product",
                    "list_price": 100.0,
                    "type": "service",
                    "sale_ok": True,
                    "purchase_ok": False,
                    "fiscal_type": PRODUCT_FISCAL_TYPE_SERVICE,
                    "tax_icms_or_issqn": "issqn",
                }
            )
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.default_quotation_product_id",
            str(cls.hours_product.product_variant_id.id),
        )
        support_tmpl = (
            cls.env["product.template"]
            .with_company(cls.company)
            .create(
                {
                    "name": "Budget Simulator Support Contract Product",
                    "type": "service",
                    "sale_ok": True,
                    "purchase_ok": False,
                    "fiscal_type": PRODUCT_FISCAL_TYPE_SERVICE,
                    "tax_icms_or_issqn": "issqn",
                }
            )
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.support_maintenance_contract_product_id",
            str(support_tmpl.product_variant_id.id),
        )
        migration_tmpl = (
            cls.env["product.template"]
            .with_company(cls.company)
            .create(
                {
                    "name": "Budget Simulator Migration Contract Product",
                    "type": "service",
                    "sale_ok": True,
                    "purchase_ok": False,
                    "fiscal_type": PRODUCT_FISCAL_TYPE_SERVICE,
                    "tax_icms_or_issqn": "issqn",
                }
            )
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.migration_contract_product_id",
            str(migration_tmpl.product_variant_id.id),
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.default_project_cost_percent",
            "12.5",
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.support_maintenance_contract_fixed_amount",
            "2000.0",
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "escodoo_budget_simulator.migration_contract_fixed_amount",
            "1500.0",
        )

    def _create_quotation(self, **simulation_values):
        simulation = self.BudgetSimulation.create(
            {
                "partner_id": self.partner.id,
                "company_id": self.company.id,
                "users_qty": 5,
                "company_qty": 1,
                "complexity": "low",
                "module_line_ids": [Command.create({"module_id": self.module_sale.id})],
                **simulation_values,
            }
        )
        simulation.action_confirm()
        action = simulation.action_create_quotation()
        self.assertEqual(action["res_id"], simulation.sale_order_id.id)
        return simulation

    def _assert_order_operation(self, order, operation, operation_line):
        self.assertTrue(order)
        self.assertEqual(order.fiscal_operation_id, operation)
        product_lines = order.order_line.filtered(lambda line: not line.display_type)
        self.assertTrue(product_lines)
        self.assertEqual(product_lines.fiscal_operation_id, operation)
        self.assertEqual(product_lines.fiscal_operation_line_id, operation_line)

    def test_quotation_uses_company_sale_fiscal_operation_as_fallback(self):
        self.company.write(
            {
                "sale_fiscal_operation_id": self.fo_venda.id,
                "budget_simulation_fiscal_operation_id": False,
            }
        )

        simulation = self._create_quotation()
        self._assert_order_operation(
            simulation.sale_order_id,
            self.fo_venda,
            self.env.ref("l10n_br_fiscal.fo_venda_servico"),
        )
        self.assertFalse(simulation.support_contract_sale_order_id)
        self.assertFalse(simulation.migration_contract_sale_order_id)

    def test_simulation_fiscal_operation_and_position_take_precedence(self):
        position = self.env["account.fiscal.position"].create(
            {"name": "Budget Simulator Position", "company_id": self.company.id}
        )
        alternate = (
            self.env["l10n_br_fiscal.operation"]
            .with_company(self.company)
            .create(
                {
                    "code": uuid4().hex,
                    "name": "Budget Simulator Sale",
                    "fiscal_operation_type": "out",
                    "fiscal_type": "sale",
                    "state": "approved",
                    "fiscal_position_id": position.id,
                }
            )
        )
        operation_line = self.env.ref("l10n_br_fiscal.fo_venda_servico").copy(
            {"fiscal_operation_id": alternate.id, "state": "approved"}
        )
        self.company.write(
            {
                "sale_fiscal_operation_id": self.fo_venda.id,
                "budget_simulation_fiscal_operation_id": alternate.id,
            }
        )

        simulation = self._create_quotation()
        self._assert_order_operation(
            simulation.sale_order_id, alternate, operation_line
        )
        self.assertEqual(simulation.sale_order_id.fiscal_position_id, position)

    def test_contract_prices_use_implementation_total_after_fiscal_operation(self):
        account_tax = self.env["account.tax"].create(
            {
                "name": "Budget Simulator Sale Tax",
                "amount": 10.0,
                "type_tax_use": "sale",
                "company_id": self.company.id,
            }
        )
        self.hours_product.taxes_id = [Command.set(account_tax.ids)]
        self.company.write(
            {
                "sale_fiscal_operation_id": False,
                "budget_simulation_fiscal_operation_id": False,
            }
        )
        untargeted_order = self._create_quotation().sale_order_id
        self.assertFalse(untargeted_order.fiscal_operation_id)
        self.assertGreater(untargeted_order.amount_tax, 0)

        self.company.budget_simulation_fiscal_operation_id = self.fo_venda
        simulation = self._create_quotation(
            generate_support_contract_quotation=True,
            generate_migration_contract_quotation=True,
        )
        implementation = simulation.sale_order_id
        self.assertNotEqual(implementation.amount_total, untargeted_order.amount_total)
        operation_line = self.env.ref("l10n_br_fiscal.fo_venda_servico")
        self._assert_order_operation(implementation, self.fo_venda, operation_line)
        expected_cost = implementation.amount_total * 0.125
        self.assertAlmostEqual(simulation.project_cost_amount, expected_cost, places=2)
        for order, fixed_amount in (
            (simulation.support_contract_sale_order_id, 2000.0),
            (simulation.migration_contract_sale_order_id, 1500.0),
        ):
            self._assert_order_operation(order, self.fo_venda, operation_line)
            self.assertAlmostEqual(
                order.order_line.price_unit, fixed_amount + expected_cost, places=2
            )

        simulation.action_set_draft()
        self.assertEqual(simulation.state, "draft")
        self.assertFalse(simulation.sale_order_id)
        self.assertFalse(simulation.support_contract_sale_order_id)
        self.assertFalse(simulation.migration_contract_sale_order_id)

    def test_settings_save_default_project_cost_percentage(self):
        settings_model = self.env["res.config.settings"]
        field = "budget_default_project_cost_percent"
        self.assertEqual(settings_model.default_get([field])[field], 12.5)

        settings_model.create({field: 25.0}).set_values()
        self.assertEqual(
            self.BudgetSimulation.default_get(["project_cost_percent"])[
                "project_cost_percent"
            ],
            25.0,
        )

    def test_project_cost_uses_quotation_currency(self):
        foreign_currency = self.env.ref("base.USD")
        if foreign_currency == self.company.currency_id:
            foreign_currency = self.env.ref("base.EUR")
        foreign_currency.active = True
        pricelist = self.env["product.pricelist"].create(
            {
                "name": "Budget Simulator Foreign Currency",
                "company_id": self.company.id,
                "currency_id": foreign_currency.id,
            }
        )
        self.partner.with_company(self.company).property_product_pricelist = pricelist

        simulation = self._create_quotation()
        self.assertEqual(simulation.sale_order_id.currency_id, foreign_currency)
        self.assertEqual(simulation.project_cost_currency_id, foreign_currency)
