# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import datetime

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class Assessment(models.Model):
    _name = "hr_behavioral_assessment.assessment"
    _description = "Behavioral Assessment"
    _order = "id desc"

    name = fields.Char(
        string="Reference",
        default="New",
        required=True,
        copy=False,
        readonly=True,
    )
    questionary_id = fields.Many2one(
        "hr_behavioral_assessment.questionary",
        string="Questionary",
        required=True,
        ondelete="restrict",
    )
    employee_id = fields.Many2one("hr.employee", string="Employee", required=True)
    respondent_id = fields.Many2one(
        "hr.employee",
        string="Respondent",
        help="Who answers the questionnaire. Defaults to the employee "
        "(self-assessment); set a different person for two-way feedback.",
    )
    responsible_id = fields.Many2one(
        "res.users",
        string="Responsible",
        default=lambda self: self.env.user,
        required=True,
    )
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("sent", "Sent"),
            ("in_progress", "In Progress"),
            ("answered", "Answered"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
    )
    date_sent = fields.Datetime(string="Sent On", readonly=True)
    date_done = fields.Datetime(
        string="Concluded On",
        readonly=True,
        copy=False,
        help="When the answers were submitted and the profile computed.",
    )
    job_id = fields.Many2one(
        related="employee_id.job_id", store=True, string="Job", readonly=True
    )
    leader_id = fields.Many2one(
        related="employee_id.parent_id", store=True, string="Leader", readonly=True
    )
    is_last = fields.Boolean(
        compute="_compute_is_last",
        search="_search_is_last",
        string="Last Assessment",
        help="The most recent concluded assessment of the employee for each "
        "evaluation type.",
    )
    deadline = fields.Date()
    consent_date = fields.Datetime(string="Consent On", readonly=True, copy=False)
    consent_term_snapshot = fields.Html(
        string="Accepted Consent Term",
        readonly=True,
        copy=False,
        help="Copy of the consent term the respondent accepted, kept as proof.",
    )
    answer_ids = fields.One2many(
        "hr_behavioral_assessment.answer", "assessment_id", string="Answers"
    )
    profile_id = fields.Many2one(
        "hr_behavioral_assessment.profile", string="Profile", readonly=True
    )
    overall_score = fields.Float(
        related="profile_id.overall_score",
        store=True,
        group_operator="avg",
        digits=(16, 2),
    )
    cycle_id = fields.Many2one(
        "hr_behavioral_assessment.cycle",
        string="Cycle",
        ondelete="restrict",
        index=True,
    )
    cycle_release_date = fields.Date(
        related="cycle_id.release_date", store=True, string="Release Date"
    )
    adherence = fields.Float(
        compute="_compute_adherence",
        store=True,
        group_operator="avg",
        digits=(5, 1),
        string="Adherence (%)",
        help="100 when concluded, 0 when only sent. Drafts and cancelled "
        "assessments are left out. The average in a pivot is the adherence rate.",
    )

    @api.depends("state")
    def _compute_adherence(self):
        for assessment in self:
            if assessment.state in ("draft", "cancelled"):
                assessment.adherence = False
            else:
                assessment.adherence = 100.0 if assessment.state == "done" else 0.0

    evaluation_type = fields.Selection(
        [
            ("self", "Self-assessment"),
            ("manager", "Manager evaluates employee"),
            ("upward", "Employee evaluates manager"),
            ("peers", "Peer evaluation"),
        ],
    )
    respondent_email = fields.Char(compute="_compute_respondent_email")
    portal_url = fields.Char(compute="_compute_portal_url")

    @api.depends("respondent_id.work_email", "respondent_id.user_id.email")
    def _compute_respondent_email(self):
        for assessment in self:
            respondent = assessment.respondent_id
            assessment.respondent_email = (
                respondent.work_email or respondent.user_id.email or False
            )

    def _compute_portal_url(self):
        base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        for assessment in self:
            assessment.portal_url = (
                f"{base_url}/my/assessments/{assessment.id}" if assessment.id else False
            )

    @api.constrains("respondent_id", "questionary_id")
    def _check_respondent_job(self):
        for assessment in self:
            jobs = assessment.questionary_id.job_ids
            if not jobs or not assessment.respondent_id:
                continue
            if assessment.respondent_id.job_id not in jobs:
                raise ValidationError(
                    _(
                        "%(name)s cannot answer this questionary: their job is not "
                        "one of the respondent jobs of the questionary.",
                        name=assessment.respondent_id.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = (
                    self.env["ir.sequence"].next_by_code(
                        "hr_behavioral_assessment.assessment"
                    )
                    or "New"
                )
        return super().create(vals_list)

    def _invitation_template(self):
        """Self-assessments get their own e-mail; the others use the invitation."""
        self.ensure_one()
        xmlid = (
            "mail_template_assessment_self"
            if self.evaluation_type == "self"
            else "mail_template_assessment_invitation"
        )
        return self.env.ref(f"escodoo_hr_behavioral_assessment.{xmlid}")

    def action_send(self):
        """Mark the assessment as sent and e-mail the respondent the link."""
        self.ensure_one()
        if not self.respondent_email:
            raise UserError(
                _(
                    "The respondent %s has no e-mail. Set the work e-mail of the "
                    "employee or the e-mail of its user.",
                    self.respondent_id.name,
                )
            )
        self.write({"state": "sent", "date_sent": fields.Datetime.now()})
        self._invitation_template().send_mail(self.id)

    def _consent_pending(self):
        """True when the questionary has a consent term not accepted yet.

        A changed term asks again: the respondent accepted the old text only.
        """
        self.ensure_one()
        term = self.questionary_id.consent_id.content
        return bool(term) and (
            not self.consent_date or self.consent_term_snapshot != term
        )

    def _accept_consent(self):
        """Record the acceptance together with the exact term that was read."""
        self.ensure_one()
        if not self._consent_pending():
            return
        self.write(
            {
                "consent_date": fields.Datetime.now(),
                "consent_term_snapshot": self.questionary_id.consent_id.content,
            }
        )

    def action_resend_invitation(self):
        """E-mail the respondent the link again, without changing the state."""
        self.ensure_one()
        if not self.respondent_email:
            raise UserError(
                _(
                    "The respondent %s has no e-mail. Set the work e-mail of the "
                    "employee or the e-mail of its user.",
                    self.respondent_id.name,
                )
            )
        self._invitation_template().send_mail(self.id, force_send=True)

    def action_done(self):
        self.ensure_one()
        self.write({"state": "done"})

    def action_cancel(self):
        self.ensure_one()
        self.write({"state": "cancelled"})

    def write(self, vals):
        if any(assessment.cycle_id.state == "released" for assessment in self):
            raise UserError(
                _("The results of a released cycle can no longer be changed.")
            )
        return super().write(vals)

    def action_compute_profile(self):
        """Compute (or recompute) the profile from the answers."""
        self.ensure_one()
        if self.cycle_id.state == "released":
            raise UserError(
                _("The results of a released cycle can no longer be changed.")
            )
        # Profiles are system-computed: nobody edits them, so write as superuser.
        assessment = self.sudo()
        profile = assessment.profile_id
        if not profile:
            profile = (
                self.env["hr_behavioral_assessment.profile"]
                .sudo()
                .create({"assessment_id": assessment.id})
            )
        profile.compute_scores()
        assessment.write(
            {
                "state": "done",
                "profile_id": profile.id,
                "date_done": fields.Datetime.now(),
            }
        )

    def _latest_done_ids(self):
        """Ids of the most recent concluded assessment per employee and type."""
        latest = {}
        for assessment in self.sudo().search([("state", "=", "done")]):
            key = (assessment.employee_id.id, assessment.evaluation_type)
            current = latest.get(key)
            if current is None or (
                assessment.date_done or datetime.min,
                assessment.id,
            ) > (current.date_done or datetime.min, current.id):
                latest[key] = assessment
        return {assessment.id for assessment in latest.values()}

    def _compute_is_last(self):
        latest = self._latest_done_ids()
        for assessment in self:
            assessment.is_last = assessment.id in latest

    def _search_is_last(self, operator, value):
        latest = list(self._latest_done_ids())
        if (operator == "=") == bool(value):
            return [("id", "in", latest)]
        return [("id", "not in", latest)]
