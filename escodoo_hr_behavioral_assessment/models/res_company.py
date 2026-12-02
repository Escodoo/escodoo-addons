# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    scale_id = fields.Many2one("hr_behavioral_assessment.scale", string="Default Scale")
    retention_employee_months = fields.Integer(default=24)
    minimum_group_responses = fields.Integer(
        default=3,
        help="Team and peer averages are shown only with at least this many "
        "responses. Lower it to show averages with fewer people (less anonymity).",
    )
    retention_auto_delete = fields.Boolean(default=True)
    retention_action = fields.Selection(
        [("anonymize", "Anonymize"), ("delete", "Delete")],
        default="anonymize",
    )
    retention_scope = fields.Selection(
        [
            ("answers_profile", "Answers and Profile"),
            ("answers_only", "Answers Only"),
        ],
        default="answers_profile",
    )
    manager_visibility = fields.Selection(
        [
            ("without_consent", "Without Consent"),
            ("with_consent", "With Consent"),
            ("none", "No Access"),
        ],
        default="with_consent",
    )
    employee_view_own = fields.Boolean(default=True)
    require_feedback_session = fields.Boolean(default=False)
    prompt_template = fields.Text()
