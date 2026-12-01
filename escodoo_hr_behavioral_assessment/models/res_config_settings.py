# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    scale_id = fields.Many2one(
        related="company_id.scale_id",
        readonly=False,
    )
    minimum_group_responses = fields.Integer(
        related="company_id.minimum_group_responses",
        readonly=False,
    )
    retention_employee_months = fields.Integer(
        related="company_id.retention_employee_months",
        readonly=False,
    )
    retention_auto_delete = fields.Boolean(
        related="company_id.retention_auto_delete",
        readonly=False,
    )
    retention_action = fields.Selection(
        related="company_id.retention_action",
        readonly=False,
    )
    retention_scope = fields.Selection(
        related="company_id.retention_scope",
        readonly=False,
    )
    manager_visibility = fields.Selection(
        related="company_id.manager_visibility",
        readonly=False,
    )
    employee_view_own = fields.Boolean(
        related="company_id.employee_view_own",
        readonly=False,
    )
    require_feedback_session = fields.Boolean(
        related="company_id.require_feedback_session",
        readonly=False,
    )
    prompt_template = fields.Text(
        related="company_id.prompt_template",
        readonly=False,
    )
