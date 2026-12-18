# Copyright 2026 Escodoo
# Copyright 2026 Marcus Paulo Dib Lopes
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..models.helpdesk_ticket import ENVIRONMENTS


class EnvironmentChangeWizard(models.TransientModel):
    _name = "helpdesk.environment.change.wizard"
    _description = "Request environment update"

    source_ticket_id = fields.Many2one(
        "helpdesk.ticket", string="Source HT", required=True, readonly=True
    )
    company_id = fields.Many2one(related="source_ticket_id.company_id")
    partner_id = fields.Many2one(related="source_ticket_id.partner_id")
    commercial_partner_id = fields.Many2one(
        related="source_ticket_id.commercial_partner_id"
    )
    project_id = fields.Many2one(related="source_ticket_id.project_id")
    task_id = fields.Many2one(related="source_ticket_id.task_id")
    team_id = fields.Many2one(
        "helpdesk.ticket.team", string="Team", compute="_compute_routing"
    )
    category_id = fields.Many2one(
        "helpdesk.ticket.category", string="Category", compute="_compute_routing"
    )
    team_user_ids = fields.Many2many(related="team_id.user_ids")
    environment = fields.Selection(ENVIRONMENTS, required=True, default="staging")
    user_id = fields.Many2one("res.users", string="Responsible", required=True)
    release_ref = fields.Char(string="PR / version or commit", required=True)
    scope = fields.Text(required=True)
    window_start = fields.Datetime(string="Requested window start", required=True)
    window_end = fields.Datetime(string="Requested window end", required=True)
    staging_ticket_id = fields.Many2one("helpdesk.ticket", string="Staging ticket")

    @api.model
    def default_get(self, field_names):
        values = super().default_get(field_names)
        source_id = values.get("source_ticket_id") or self.env.context.get(
            "default_source_ticket_id"
        )
        if source_id and "user_id" in field_names and not values.get("user_id"):
            source = self.env["helpdesk.ticket"].browse(source_id)
            team = source.company_id.environment_update_team_id
            responsible = team.user_id or self.env.user
            if (
                responsible.active
                and not responsible.share
                and responsible in team.user_ids
            ):
                values["user_id"] = responsible.id
        return values

    @api.depends(
        "company_id.environment_update_team_id",
        "company_id.environment_update_category_id",
    )
    def _compute_routing(self):
        for wizard in self:
            wizard.team_id = wizard.category_id = False
            if wizard.company_id:
                team, category = wizard.company_id._get_environment_change_routing()
                wizard.team_id = team
                wizard.category_id = category

    @api.onchange("environment", "source_ticket_id")
    def _onchange_environment(self):
        self.staging_ticket_id = False
        if self.environment == "production" and self.source_ticket_id:
            candidates = self.env["helpdesk.ticket"].search(
                [
                    ("source_ticket_id", "=", self.source_ticket_id.id),
                    ("change_environment", "=", "staging"),
                    ("company_id", "=", self.company_id.id),
                    ("partner_id", "=", self.partner_id.id),
                    ("project_id", "=", self.project_id.id),
                    ("task_id", "=", self.task_id.id),
                ],
                limit=2,
            )
            if len(candidates) == 1:
                self.staging_ticket_id = candidates

    def _prepare_description(self):
        self.ensure_one()
        environment = dict(
            self._fields["environment"]._description_selection(self.env)
        )[self.environment]
        rows = [
            (_("Environment"), environment),
            (_("Customer"), self.partner_id.display_name),
            (_("Commercial Partner"), self.commercial_partner_id.display_name),
            (_("Project"), self.project_id.display_name),
            (_("Task"), self.task_id.display_name),
            (_("Source HT"), self.source_ticket_id.display_name),
            (
                _("Staging ticket"),
                self.staging_ticket_id.display_name
                if self.environment == "production"
                else "",
            ),
            (_("Responsible"), self.user_id.display_name),
            (_("PR / version or commit"), self.release_ref),
            (_("Scope"), self.scope),
            (
                _("Requested window start"),
                fields.Datetime.context_timestamp(self, self.window_start).strftime(
                    "%Y-%m-%d %H:%M %Z"
                ),
            ),
            (
                _("Requested window end"),
                fields.Datetime.context_timestamp(self, self.window_end).strftime(
                    "%Y-%m-%d %H:%M %Z"
                ),
            ),
        ]
        description = Markup("<h2>%s</h2>") % _("Environment change request")
        for label, value in rows:
            # Markup escapes all user input before preserving line breaks.
            value = (Markup("%s") % (value or "")).replace("\n", Markup("<br/>"))
            description += Markup("<p><strong>%s:</strong> %s</p>") % (label, value)
        description += Markup("<h3>%s</h3>") % _("Execution — Infrastructure")
        for label in (
            _("Actual start"),
            _("Actual end"),
            _("Execution result"),
            _("Evidence"),
            _("Rollback"),
        ):
            description += Markup("<p><strong>%s:</strong> </p>") % label
        return description

    def action_confirm(self):
        self.ensure_one()
        self.check_access_rights("write")
        self.check_access_rule("write")
        source = self.source_ticket_id.exists()
        if not source:
            raise UserError(_("The source HT no longer exists."))
        source._check_environment_change_source()
        team, category = source.company_id._get_environment_change_routing()
        if (
            not self.user_id.active
            or self.user_id.share
            or self.user_id not in team.user_ids
        ):
            raise ValidationError(
                _("Select an active internal member of the change team.")
            )
        if not (self.release_ref or "").strip() or not (self.scope or "").strip():
            raise ValidationError(_("Provide a PR / version or commit and the scope."))
        if (
            not self.window_start
            or not self.window_end
            or self.window_end <= self.window_start
        ):
            raise ValidationError(_("The requested window must end after its start."))
        staging = self.staging_ticket_id if self.environment == "production" else False
        if self.environment == "production" and not staging:
            raise ValidationError(
                _("Select a Staging ticket for the same source HT and task.")
            )
        if staging:
            staging.check_access_rights("read")
            staging.check_access_rule("read")
        stage = team._get_applicable_stages().filtered(lambda s: not s.closed)[:1]
        if not stage:
            raise UserError(
                _("Configure an open stage for the environment change team.")
            )
        # Discard source form defaults, including state, dates and chatter defaults.
        context = {
            k: v for k, v in self.env.context.items() if not k.startswith("default_")
        }
        # pylint: disable=context-overridden
        ticket = (
            self.env["helpdesk.ticket"]
            .with_context(context)
            .create(
                {
                    "name": _(
                        "[%(customer)s] Update %(environment)s",
                        customer=self.commercial_partner_id.name,
                        environment=dict(
                            self._fields["environment"]._description_selection(self.env)
                        )[self.environment],
                    ),
                    "description": self._prepare_description(),
                    "company_id": source.company_id.id,
                    "partner_id": source.partner_id.id,
                    "partner_name": source.partner_name,
                    "partner_email": source.partner_email,
                    "project_id": source.project_id.id,
                    "task_id": source.task_id.id,
                    "team_id": team.id,
                    "category_id": category.id,
                    "user_id": self.user_id.id,
                    "source_ticket_id": source.id,
                    "change_environment": self.environment,
                    "staging_ticket_id": staging.id if staging else False,
                    "stage_id": stage.id,
                    "closed_date": False,
                    "kanban_state": "normal",
                }
            )
        )
        # The related-tickets addon creates the reverse links on write.
        related = source | staging if staging else source
        ticket.write({"related_ticket_ids": [Command.link(t.id) for t in related]})
        return ticket.open_ticket()
