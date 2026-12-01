# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class Questionary(models.Model):
    _name = "hr_behavioral_assessment.questionary"
    _description = "Behavioral Assessment Questionary"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char()
    type = fields.Selection(
        [("generic", "Generic")],
        default="generic",
        required=True,
    )
    description = fields.Html(translate=True)
    active = fields.Boolean(default=True)
    scale_id = fields.Many2one("hr_behavioral_assessment.scale", string="Scale")
    topic_ids = fields.One2many(
        "hr_behavioral_assessment.topic", "questionary_id", string="Topics"
    )
    job_ids = fields.Many2many(
        "hr.job",
        string="Respondent Jobs",
        help="Only employees holding one of these jobs can answer this "
        "questionary. Leave empty to allow any job.",
    )
    evaluate_self = fields.Boolean(string="Self-assessment")
    evaluate_manager = fields.Boolean(
        string="Manager evaluates employee",
        help="The direct manager answers about each employee.",
    )
    evaluate_upward = fields.Boolean(
        string="Employee evaluates manager",
        help="Each employee answers about their direct manager.",
    )
    evaluate_peers = fields.Boolean(
        string="Peer evaluation",
        help="Each employee is answered by the colleagues with the same manager.",
    )
    consent_id = fields.Many2one(
        "hr_behavioral_assessment.consent",
        string="Consent Term",
        ondelete="restrict",
        help="Popup shown when the respondent opens this questionary. "
        "Leave empty when no consent is needed.",
    )

    def _is_allowed_respondent(self, employee):
        self.ensure_one()
        return not self.job_ids or employee.job_id in self.job_ids

    def _evaluation_pairs(self):
        """Return (employee, respondent, evaluation type) for the enabled types."""
        self.ensure_one()
        pairs = []
        for employee in self.env["hr.employee"].search([]):
            if self.evaluate_self:
                pairs.append((employee, employee, "self"))
            manager = employee.parent_id
            if not manager:
                continue
            if self.evaluate_manager:
                pairs.append((employee, manager, "manager"))
            if self.evaluate_upward:
                pairs.append((manager, employee, "upward"))
            if self.evaluate_peers:
                pairs.extend(
                    (employee, peer, "peers") for peer in manager.child_ids - employee
                )
        return pairs

    def _generate_assessments(self, cycle):
        """Create draft assessments of this questionary in the given cycle."""
        self.ensure_one()
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        existing = {
            (a.employee_id.id, a.respondent_id.id, a.evaluation_type)
            for a in Assessment.search(
                [
                    ("questionary_id", "=", self.id),
                    ("cycle_id", "=", cycle.id),
                    ("state", "!=", "cancelled"),
                ]
            )
        }
        vals_list = []
        skipped = 0
        for employee, respondent, evaluation_type in self._evaluation_pairs():
            key = (employee.id, respondent.id, evaluation_type)
            if key in existing:
                continue
            if not self._is_allowed_respondent(respondent):
                skipped += 1
                continue
            existing.add(key)
            vals_list.append(
                {
                    "questionary_id": self.id,
                    "cycle_id": cycle.id,
                    "employee_id": employee.id,
                    "respondent_id": respondent.id,
                    "evaluation_type": evaluation_type,
                }
            )
        Assessment.create(vals_list)
        return len(vals_list), skipped
