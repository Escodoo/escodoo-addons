# Copyright 2026 Marcus Paulo Dib Lopes
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import _, fields, models
from odoo.exceptions import UserError


class ResCompany(models.Model):
    _inherit = "res.company"

    environment_update_team_id = fields.Many2one(
        "helpdesk.ticket.team",
        string="Environment update team",
        domain="[('company_id', 'in', [False, id])]",
        help="Fixed team used for environment update requests from this company.",
    )

    environment_update_category_id = fields.Many2one(
        "helpdesk.ticket.category",
        string="Environment update category",
        domain="[('company_id', 'in', [False, id])]",
        help="Category applied to new environment update requests for this company.",
    )

    def _get_environment_change_routing(self):
        self.ensure_one()
        team = self.environment_update_team_id
        if not team.active or (team.company_id and team.company_id != self):
            raise UserError(
                _("Configure an active environment update team in Helpdesk settings.")
            )
        category = self.environment_update_category_id or self.env[
            "helpdesk.ticket.category"
        ].search(
            [
                ("name", "=", "Solicitação de Mudança"),
                ("company_id", "in", [False, self.id]),
            ],
            limit=2,
        )
        if (
            len(category) != 1
            or not category.active
            or (category.company_id and category.company_id != self)
        ):
            raise UserError(
                _(
                    "Configure an active environment update category "
                    "in Helpdesk settings."
                )
            )
        for record in (team, category):
            record.check_access_rights("read")
            record.check_access_rule("read")
        return team, category
