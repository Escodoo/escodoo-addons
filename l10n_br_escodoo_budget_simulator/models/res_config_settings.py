# Copyright 2024 - TODAY, Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    support_maintenance_contract_product_id = fields.Many2one(
        "product.product",
        string="Support/Maintenance Contract Product",
        domain=[("type", "=", "service"), ("sale_ok", "=", True)],
        config_parameter=(
            "escodoo_budget_simulator.support_maintenance_contract_product_id"
        ),
    )
    migration_contract_product_id = fields.Many2one(
        "product.product",
        domain=[("type", "=", "service"), ("sale_ok", "=", True)],
        config_parameter="escodoo_budget_simulator.migration_contract_product_id",
    )
    budget_default_project_cost_percent = fields.Float(
        string="Default Project Cost Percentage",
        config_parameter="escodoo_budget_simulator.default_project_cost_percent",
    )
    support_maintenance_contract_fixed_amount = fields.Float(
        string="Support/Maintenance Fixed Amount",
        config_parameter=(
            "escodoo_budget_simulator.support_maintenance_contract_fixed_amount"
        ),
    )
    migration_contract_fixed_amount = fields.Float(
        string="Migration Fixed Amount",
        config_parameter="escodoo_budget_simulator.migration_contract_fixed_amount",
    )
