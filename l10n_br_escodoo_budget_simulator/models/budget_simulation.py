# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# Copyright 2024 - TODAY, Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class BudgetSimulation(models.Model):
    _inherit = "budget.simulation"

    support_contract_sale_order_id = fields.Many2one(
        "sale.order",
        string="Support Contract Quotation",
        readonly=True,
        copy=False,
        tracking=True,
    )
    migration_contract_sale_order_id = fields.Many2one(
        "sale.order",
        string="Migration Contract Quotation",
        readonly=True,
        copy=False,
        tracking=True,
    )
    generate_support_contract_quotation = fields.Boolean(
        help="Also create a quotation for the support and maintenance contract.",
    )
    generate_migration_contract_quotation = fields.Boolean(
        help="Also create a quotation for the migration contract.",
    )
    project_cost_percent = fields.Float(
        string="Project Cost Percentage",
        default=lambda self: self._default_project_cost_percent(),
        help="Percentage of the implementation quotation total used as project cost.",
    )
    project_cost_currency_id = fields.Many2one(related="sale_order_id.currency_id")
    project_cost_amount = fields.Float(
        string="Project Cost",
        compute="_compute_project_cost_amount",
        store=True,
    )

    @api.model
    def _default_project_cost_percent(self):
        return float(
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("escodoo_budget_simulator.default_project_cost_percent", "0.0")
        )

    @api.depends("project_cost_percent", "sale_order_id.amount_total")
    def _compute_project_cost_amount(self):
        for simulation in self:
            simulation.project_cost_amount = (
                simulation.sale_order_id.amount_total
                * simulation.project_cost_percent
                / 100.0
            )

    def action_set_draft(self):
        self.ensure_one()
        was_draft = self.state == "draft"
        result = super().action_set_draft()
        if not was_draft and self.state == "draft":
            self.write(
                {
                    "support_contract_sale_order_id": False,
                    "migration_contract_sale_order_id": False,
                }
            )
        return result

    def action_create_quotation(self):
        self.ensure_one()
        self = self.with_company(self.company_id)
        result = super().action_create_quotation()
        company = self.company_id
        operation = (
            company.budget_simulation_fiscal_operation_id
            or company.sale_fiscal_operation_id
        )
        order_vals = {}
        if operation:
            order_vals["fiscal_operation_id"] = operation.id
            if operation.fiscal_position_id:
                order_vals["fiscal_position_id"] = operation.fiscal_position_id.id
            self.sale_order_id.write(order_vals)
            lines = self.sale_order_id.order_line.filtered(
                lambda line: not line.display_type
            )
            lines.fiscal_operation_id = operation

        if self.generate_support_contract_quotation:
            self.support_contract_sale_order_id = self._create_contract_quotation(
                "support_maintenance_contract",
                _("Support Contract"),
                _("Support and Maintenance Contract"),
                order_vals,
            )
        if self.generate_migration_contract_quotation:
            self.migration_contract_sale_order_id = self._create_contract_quotation(
                "migration_contract",
                _("Migration Contract"),
                _("Migration Contract"),
                order_vals,
            )
        return result

    def _create_contract_quotation(self, parameter, suffix, line_name, order_vals):
        config = self.env["ir.config_parameter"].sudo()
        prefix = f"escodoo_budget_simulator.{parameter}"
        product_id = config.get_param(f"{prefix}_product_id")
        if not product_id:
            raise UserError(
                _(
                    "Set the product for %(contract)s in Budget Simulator settings.",
                    contract=suffix,
                )
            )
        product = self.env["product.product"].browse(int(product_id)).exists()
        if not product or product.type != "service" or not product.sale_ok:
            raise UserError(
                _(
                    "Select a saleable service product for %(contract)s.",
                    contract=suffix,
                )
            )
        fixed_amount = float(config.get_param(f"{prefix}_fixed_amount", "0.0"))
        contract = self.env["sale.order"].create(
            {
                **order_vals,
                "partner_id": self.partner_id.id,
                "company_id": self.company_id.id,
                "client_order_ref": f"{self.name} - {suffix}",
                "note": self.description or "",
            }
        )
        self.env["sale.order.line"].create(
            {
                "order_id": contract.id,
                "product_id": product.id,
                "fiscal_operation_id": contract.fiscal_operation_id.id,
                "name": line_name,
                "product_uom_qty": 1.0,
                "price_unit": fixed_amount + self.project_cost_amount,
            }
        )
        return contract
