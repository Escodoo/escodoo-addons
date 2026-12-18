# Copyright 2026 Escodoo
# Copyright 2025 Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# Copyright 2026 Marcus Paulo Dib Lopes
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

ENVIRONMENTS = [("staging", "Staging"), ("production", "Production")]


class HelpdeskTicket(models.Model):
    _inherit = "helpdesk.ticket"

    change_environment = fields.Selection(
        ENVIRONMENTS, string="Environment", copy=False, index=True
    )
    source_ticket_id = fields.Many2one(
        "helpdesk.ticket",
        string="Source HT",
        copy=False,
        index=True,
        check_company=True,
        ondelete="restrict",
    )
    staging_ticket_id = fields.Many2one(
        "helpdesk.ticket",
        string="Staging ticket",
        copy=False,
        check_company=True,
        ondelete="restrict",
    )
    environment_change_ids = fields.One2many(
        "helpdesk.ticket", "source_ticket_id", string="Environment changes"
    )

    def _check_environment_change_source(self):
        self.ensure_one()
        self.check_access_rights("read")
        self.check_access_rule("read")
        if self.change_environment or self.source_ticket_id:
            raise ValidationError(_("Request the change from the main ticket."))
        if not self.partner_id or not self.project_id or not self.task_id:
            raise ValidationError(
                _("The main ticket must have a customer, project and task.")
            )
        if self.task_id.project_id != self.project_id:
            raise ValidationError(_("The task must belong to the ticket's project."))

    @api.constrains(
        "change_environment",
        "source_ticket_id",
        "staging_ticket_id",
        "company_id",
        "partner_id",
        "project_id",
        "task_id",
    )
    def _check_environment_change_links(self):
        for ticket in self:
            if not ticket.change_environment:
                if ticket.source_ticket_id or ticket.staging_ticket_id:
                    raise ValidationError(_("Select the change environment."))
                continue
            source = ticket.source_ticket_id
            if not source or source == ticket:
                raise ValidationError(_("An environment change requires a source HT."))
            source._check_environment_change_source()
            for field in ("company_id", "partner_id", "project_id", "task_id"):
                if ticket[field] != source[field]:
                    raise ValidationError(
                        _(
                            "The change must retain the source HT's company, customer, "
                            "project and task."
                        )
                    )
            staging = ticket.staging_ticket_id
            if ticket.change_environment == "production":
                if (
                    not staging
                    or staging == ticket
                    or (
                        staging.change_environment != "staging"
                        or staging.source_ticket_id != source
                        or any(
                            staging[f] != ticket[f]
                            for f in (
                                "company_id",
                                "partner_id",
                                "project_id",
                                "task_id",
                            )
                        )
                    )
                ):
                    raise ValidationError(
                        _("Select a Staging ticket for the same source HT and task.")
                    )
            elif staging:
                raise ValidationError(
                    _("Only Production can reference a Staging ticket.")
                )

    def action_request_environment_change(self):
        self.ensure_one()
        self._check_environment_change_source()
        self.env["helpdesk.environment.change.wizard"].check_access_rights("create")
        return {
            "type": "ir.actions.act_window",
            "name": _("Request environment update"),
            "res_model": "helpdesk.environment.change.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                **{
                    k: v
                    for k, v in self.env.context.items()
                    if not k.startswith("default_")
                },
                "default_source_ticket_id": self.id,
            },
        }
