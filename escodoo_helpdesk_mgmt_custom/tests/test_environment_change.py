# Copyright 2026 Escodoo
# Copyright 2026 Marcus Paulo Dib Lopes
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tests.common import new_test_user


@tagged("post_install", "-at_install")
class TestEnvironmentChange(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.user = new_test_user(
            cls.env,
            login="change_analyst",
            groups="helpdesk_mgmt.group_helpdesk_user,project.group_project_user",
        )
        cls.team = cls.env["helpdesk.ticket.team"].create(
            {
                "name": "Change team",
                "company_id": cls.company.id,
                "user_ids": [(6, 0, cls.user.ids)],
            }
        )
        cls.category = cls.env["helpdesk.ticket.category"].create(
            {
                "name": "Change category",
                "company_id": cls.company.id,
            }
        )
        cls.company.write(
            {
                "environment_update_team_id": cls.team.id,
                "environment_update_category_id": cls.category.id,
            }
        )
        # Closed comes first: the assistant must explicitly choose an open stage.
        cls.closed = cls.env["helpdesk.ticket.stage"].create(
            {
                "name": "Executed",
                "sequence": -20,
                "closed": True,
                "team_ids": [(6, 0, cls.team.ids)],
                "company_id": cls.company.id,
            }
        )
        cls.open = cls.env["helpdesk.ticket.stage"].create(
            {
                "name": "Requested",
                "sequence": -10,
                "team_ids": [(6, 0, cls.team.ids)],
                "company_id": cls.company.id,
            }
        )
        cls.partner = cls.env["res.partner"].create({"name": "Change customer"})
        cls.project = cls.env["project.project"].create({"name": "Change project"})
        cls.task = cls.env["project.task"].create(
            {
                "name": "Development",
                "project_id": cls.project.id,
            }
        )
        cls.source = cls.env["helpdesk.ticket"].create(
            {
                "name": "Development HT",
                "description": "Original execution result",
                "partner_id": cls.partner.id,
                "project_id": cls.project.id,
                "task_id": cls.task.id,
                "company_id": cls.company.id,
                "stage_id": cls.closed.id,
                "closed_date": fields.Datetime.now(),
            }
        )
        cls.source.message_post(body="Confidential original discussion")
        cls.Wizard = cls.env["helpdesk.environment.change.wizard"].with_user(cls.user)

    def _wizard(self, **values):
        start = fields.Datetime.now() + timedelta(days=1)
        vals = {
            "source_ticket_id": self.source.id,
            "environment": "staging",
            "user_id": self.user.id,
            "release_ref": "PR #123 / abcdef",
            "scope": "Update module\nRestart service",
            "window_start": start,
            "window_end": start + timedelta(hours=1),
        }
        vals.update(values)
        return self.Wizard.create(vals)

    def _confirm(self, wizard):
        action = wizard.action_confirm()
        return self.env["helpdesk.ticket"].browse(action["res_id"])

    def test_action_and_form_context(self):
        action = (
            self.source.with_user(self.user)
            .with_context(default_stage_id=self.closed.id)
            .action_request_environment_change()
        )
        self.assertNotIn("default_stage_id", action["context"])
        with Form(self.Wizard.with_context(**action["context"])) as form:
            self.assertEqual(form.source_ticket_id, self.source)
            self.assertEqual(form.partner_id, self.partner)
            self.assertEqual(
                form.commercial_partner_id, self.partner.commercial_partner_id
            )
            self.assertEqual(form.project_id, self.project)
            self.assertEqual(form.task_id, self.task)
            self.assertEqual(form.team_id, self.team)
            self.assertEqual(form.category_id, self.category)
            self.assertEqual(form.user_id, self.user)
            form.release_ref = "v1"
            form.scope = "Deploy"
            form.window_start = fields.Datetime.now()
            form.window_end = fields.Datetime.now() + timedelta(hours=1)

    def test_staging_creates_fresh_ticket(self):
        ticket = self._confirm(
            self._wizard().with_context(
                default_closed_date=fields.Datetime.now(),
                default_stage_id=self.closed.id,
                default_kanban_state="done",
                default_description="Old result",
            )
        )
        self.assertNotEqual(ticket, self.source)
        self.assertNotEqual(ticket.number, self.source.number)
        self.assertEqual(ticket.name, "[Change customer] Update Staging")
        self.assertEqual(ticket.source_ticket_id, self.source)
        self.assertEqual(ticket.related_ticket_ids, self.source)
        self.assertIn(ticket, self.source.related_ticket_ids)
        self.assertEqual(ticket.task_id, self.task)
        self.assertEqual(ticket.project_id, self.project)
        self.assertEqual(ticket.partner_id, self.partner)
        self.assertEqual(
            ticket.commercial_partner_id, self.partner.commercial_partner_id
        )
        self.assertEqual(ticket.team_id, self.team)
        self.assertEqual(ticket.category_id, self.category)
        self.assertEqual(ticket.user_id, self.user)
        self.assertEqual(ticket.stage_id, self.open)
        self.assertFalse(ticket.closed_date)
        self.assertFalse(ticket.staging_ticket_id)
        self.assertEqual(ticket.kanban_state, "normal")
        self.assertNotIn("Original execution result", ticket.description)
        self.assertNotIn(
            "Confidential original discussion",
            " ".join(str(body) for body in ticket.message_ids.mapped("body")),
        )
        self.assertIn(ticket, self.source.environment_change_ids)

    def test_production_links_closed_staging_without_copying(self):
        staging = self._confirm(self._wizard())
        staging.write({"stage_id": self.closed.id, "description": "Staging result"})
        wizard = self._wizard(environment="production")
        wizard._onchange_environment()
        self.assertEqual(wizard.staging_ticket_id, staging)
        production = self._confirm(wizard)
        self.assertEqual(production.source_ticket_id, self.source)
        self.assertEqual(production.staging_ticket_id, staging)
        self.assertEqual(production.name, "[Change customer] Update Production")
        self.assertEqual(production.related_ticket_ids, self.source | staging)
        self.assertIn(production, self.source.related_ticket_ids)
        self.assertIn(production, staging.related_ticket_ids)
        self.assertEqual(production.stage_id, self.open)
        self.assertFalse(production.closed_date)
        self.assertNotIn("Staging result", production.description)

    def test_production_requires_matching_staging(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._confirm(self._wizard(environment="production"))
        other_source = self.source.copy()
        other_staging = self._confirm(self._wizard(source_ticket_id=other_source.id))
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._confirm(
                self._wizard(
                    environment="production", staging_ticket_id=other_staging.id
                )
            )

    def test_multiple_stagings_require_selection(self):
        self._confirm(self._wizard())
        chosen = self._confirm(self._wizard())
        wizard = self._wizard(environment="production")
        wizard._onchange_environment()
        self.assertFalse(wizard.staging_ticket_id)
        wizard.staging_ticket_id = chosen
        self.assertEqual(self._confirm(wizard).staging_ticket_id, chosen)

    def test_invalid_window_scope_and_responsible(self):
        now = fields.Datetime.now()
        for vals in (
            {"window_start": now, "window_end": now},
            {"scope": "   "},
            {"release_ref": "   "},
            {"user_id": self.env.ref("base.user_admin").id},
        ):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self._confirm(self._wizard(**vals))

    def test_source_requires_development_context(self):
        self.source.task_id = False
        with self.assertRaises(ValidationError):
            self.source.action_request_environment_change()

    def test_changes_cannot_be_used_as_main_ticket(self):
        staging = self._confirm(self._wizard())
        with self.assertRaises(ValidationError):
            staging.action_request_environment_change()

    def test_portal_cannot_use_wizard(self):
        portal = new_test_user(
            self.env, login="change_portal", groups="base.group_portal"
        )
        with self.assertRaises(AccessError):
            self.Wizard.with_user(portal).create({"source_ticket_id": self.source.id})
        wizard = self._wizard()
        with self.assertRaises(AccessError):
            wizard.with_user(portal).action_confirm()

    def test_description_escapes_input_and_leaves_execution_blank(self):
        ticket = self._confirm(self._wizard(scope="<script>alert(1)</script>\nDeploy"))
        self.assertIn("&lt;script&gt;", ticket.description)
        self.assertNotIn("<script>", ticket.description)
        self.assertIn("Execution result:</strong> </p>", ticket.description)

    def test_no_open_stage(self):
        self.team._get_applicable_stages().write({"closed": True})
        with self.assertRaises(UserError):
            self._confirm(self._wizard())

    def test_routing_fails_instead_of_guessing(self):
        self.company.environment_update_team_id = False
        with self.assertRaises(UserError):
            self._confirm(self._wizard())

    def test_wrong_company_staging_is_rejected(self):
        staging = self._confirm(self._wizard())
        company = self.env["res.company"].create({"name": "Other change company"})
        # ORM constraints must also protect integrations outside the wizard.
        with self.assertRaises(UserError), self.cr.savepoint():
            staging.write({"company_id": company.id})

    def test_existing_category_can_be_reused_without_explicit_setting(self):
        self.category.name = "Solicitação de Mudança"
        self.company.environment_update_category_id = False
        self.assertEqual(self._confirm(self._wizard()).category_id, self.category)

    def test_missing_category_blocks_creation(self):
        self.company.environment_update_category_id = False
        with self.assertRaises(UserError):
            self._confirm(self._wizard())
