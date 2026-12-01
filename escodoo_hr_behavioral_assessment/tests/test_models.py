# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from ..models.hr_employee import released_domain


class TestAssessmentProfile(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.scale = cls.env["hr_behavioral_assessment.scale"].create(
            {
                "name": "1 to 4",
                "min_value": 1,
                "max_value": 4,
            }
        )
        cls.questionary = cls.env["hr_behavioral_assessment.questionary"].create(
            {
                "name": "Test Questionary",
                "scale_id": cls.scale.id,
            }
        )
        cls.topic = cls.env["hr_behavioral_assessment.topic"].create(
            {
                "name": "Communication",
                "questionary_id": cls.questionary.id,
                "weight": 60,
            }
        )
        cls.other_topic = cls.env["hr_behavioral_assessment.topic"].create(
            {
                "name": "Other",
                "questionary_id": cls.questionary.id,
                "weight": 40,
            }
        )
        cls.q1 = cls.env["hr_behavioral_assessment.question"].create(
            {
                "text": "I communicate clearly",
                "topic_id": cls.topic.id,
            }
        )
        cls.q2 = cls.env["hr_behavioral_assessment.question"].create(
            {
                "text": "I avoid conflicts",
                "topic_id": cls.topic.id,
                "inverted": True,
            }
        )
        cls.q3 = cls.env["hr_behavioral_assessment.question"].create(
            {
                "text": "I plan my work",
                "topic_id": cls.other_topic.id,
            }
        )
        cls.employee = cls.env["hr.employee"].create({"name": "John Doe"})
        cls.assessment = cls.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": cls.questionary.id,
                "employee_id": cls.employee.id,
            }
        )

    def _answer(self, question, value):
        return self.env["hr_behavioral_assessment.answer"].create(
            {
                "assessment_id": self.assessment.id,
                "question_id": question.id,
                "value": value,
            }
        )

    def test_topic_score_is_average_of_answers(self):
        self._answer(self.q1, 4)
        self._answer(self.q2, 1)  # inverted on a 1-4 scale -> 4
        self.assessment.action_compute_profile()
        profile = self.assessment.profile_id
        line = profile.profile_topic_ids.filtered(
            lambda line: line.topic_id == self.topic
        )
        self.assertEqual(len(line), 1)
        # (4 + 4) / 2 = 4.0
        self.assertAlmostEqual(line.score, 4.0, places=2)

    def test_overall_score_weights_topics(self):
        self._answer(self.q1, 4)
        self._answer(self.q2, 1)  # -> 4
        self._answer(self.q3, 2)  # other topic -> 2
        self.assessment.action_compute_profile()
        # Communication (60%) = 4.0, Other (40%) = 2.0 -> 3.2
        self.assertAlmostEqual(self.assessment.profile_id.overall_score, 3.2, places=2)

    def test_recompute_does_not_duplicate_topic_lines(self):
        self._answer(self.q1, 3)
        self.assessment.action_compute_profile()
        self.assessment.action_compute_profile()
        self.assertEqual(len(self.assessment.profile_id.profile_topic_ids), 1)

    def test_respondent_must_hold_an_allowed_job(self):
        analyst = self.env["hr.job"].create({"name": "Analyst"})
        manager = self.env["hr.job"].create({"name": "Manager"})
        self.questionary.job_ids = [(6, 0, [analyst.id])]
        analyst_employee = self.env["hr.employee"].create(
            {"name": "Jane Roe", "job_id": analyst.id}
        )
        manager_employee = self.env["hr.employee"].create(
            {"name": "Max Boss", "job_id": manager.id}
        )
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": analyst_employee.id,
            }
        )
        self.assertTrue(assessment)
        with self.assertRaises(ValidationError):
            assessment.respondent_id = manager_employee

    def _make_user(self, group_xmlid, login):
        group = self.env.ref(group_xmlid)
        return self.env["res.users"].create(
            {
                "name": login,
                "login": login,
                "groups_id": [(6, 0, [group.id, self.env.ref("base.group_user").id])],
            }
        )

    def test_evaluator_cannot_create_assessment(self):
        evaluator = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_evaluator",
        )
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env["hr_behavioral_assessment.assessment"].with_user(evaluator).create(
                {
                    "questionary_id": self.questionary.id,
                    "employee_id": self.employee.id,
                }
            )

    def test_evaluator_does_not_see_the_app_menu(self):
        evaluator = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_menu_evaluator",
        )
        root = self.env.ref(
            "escodoo_hr_behavioral_assessment.menu_hr_behavioral_assessment_root"
        )
        visible = self.env["ir.ui.menu"].with_user(evaluator)._visible_menu_ids()
        self.assertNotIn(root.id, visible)
        manager = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_manager",
            "bha_menu_manager",
        )
        visible = self.env["ir.ui.menu"].with_user(manager)._visible_menu_ids()
        self.assertIn(root.id, visible)

    def test_topic_scores_on_employee_only_self_and_manager(self):
        self.assessment.evaluation_type = "self"
        self._answer(self.q1, 4)
        self.assessment.action_compute_profile()
        peer_respondent = self.env["hr.employee"].create({"name": "Colleague"})
        peer = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": peer_respondent.id,
                "evaluation_type": "peers",
            }
        )
        self.env["hr_behavioral_assessment.answer"].create(
            {"assessment_id": peer.id, "question_id": self.q3.id, "value": 1}
        )
        peer.action_compute_profile()
        manager = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_manager",
            "bha_topic_manager",
        )
        self.employee.invalidate_recordset()
        lines = self.employee.with_user(manager).behavioral_topic_score_ids
        self.assertIn(self.topic, lines.topic_id)
        self.assertEqual(set(lines.mapped("evaluation_type")), {"self"})

    def test_profile_cannot_be_edited_by_manager(self):
        self._answer(self.q1, 3)
        self.assessment.action_compute_profile()
        profile = self.assessment.profile_id
        manager = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_manager",
            "bha_manager_profile",
        )
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            profile.with_user(manager).write({"overall_score": 5})

    def _peer_assessment(self, target, score):
        respondent = self.env["hr.employee"].create({"name": f"Peer {score}"})
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": target.id,
                "respondent_id": respondent.id,
                "evaluation_type": "peers",
                "state": "done",
            }
        )
        profile = self.env["hr_behavioral_assessment.profile"].create(
            {"assessment_id": assessment.id, "overall_score": score}
        )
        assessment.profile_id = profile
        return assessment

    def test_peer_average_hidden_below_minimum_responses(self):
        target = self.env["hr.employee"].create({"name": "Target Person"})
        self._peer_assessment(target, 2)
        self._peer_assessment(target, 4)
        self.assertFalse(target.behavioral_peer_enough)
        self.assertEqual(target.behavioral_peer_average, 0.0)
        self._peer_assessment(target, 3)
        self.assertTrue(target.behavioral_peer_enough)
        self.assertAlmostEqual(target.behavioral_peer_average, 3.0, places=2)

    def test_job_average_hidden_below_minimum(self):
        job = self.env["hr.job"].create({"name": "Job Average Test"})
        employees = self.env["hr.employee"].create(
            [{"name": f"Job Person {i}", "job_id": job.id} for i in range(3)]
        )
        self._peer_assessment(employees[0], 2)
        self._peer_assessment(employees[1], 4)
        job.invalidate_recordset()
        self.assertEqual(job.behavioral_count, 2)
        self.assertFalse(job.behavioral_enough)
        self.assertEqual(job.behavioral_average, 0.0)
        self._peer_assessment(employees[2], 3)
        job.invalidate_recordset()
        self.assertEqual(job.behavioral_count, 3)
        self.assertTrue(job.behavioral_enough)
        self.assertAlmostEqual(job.behavioral_average, 3.0, places=2)

    def test_employee_score_is_average_of_concluded_assessments(self):
        target = self.env["hr.employee"].create({"name": "Score Person"})
        self._peer_assessment(target, 2)
        self._peer_assessment(target, 4)
        target.invalidate_recordset()
        self.assertEqual(target.behavioral_score_count, 2)
        self.assertAlmostEqual(target.behavioral_score, 3.0, places=2)

    def test_team_tab_only_for_the_leader(self):
        leader_user = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_leader",
        )
        other_user = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_other",
        )
        leader = self.env["hr.employee"].create(
            {"name": "Leader Person", "user_id": leader_user.id}
        )
        self.assertTrue(leader.with_user(leader_user).behavioral_can_see_team)
        leader.invalidate_recordset()
        self.assertFalse(leader.with_user(other_user).behavioral_can_see_team)

    def test_leader_team_score_needs_minimum_members(self):
        leader = self.env["hr.employee"].create({"name": "Team Leader"})
        members = self.env["hr.employee"].create(
            [{"name": f"Member {i}", "parent_id": leader.id} for i in range(3)]
        )
        self._peer_assessment(members[0], 2)
        self._peer_assessment(members[1], 4)
        (leader | members).invalidate_recordset()
        self.assertEqual(leader.behavioral_team_count, 2)
        self.assertFalse(leader.behavioral_team_enough)
        self._peer_assessment(members[2], 3)
        (leader | members).invalidate_recordset()
        self.assertTrue(leader.behavioral_team_enough)
        self.assertAlmostEqual(leader.behavioral_team_score, 3.0, places=2)

    def test_drill_down_actions_filter_the_right_records(self):
        leader = self.env["hr.employee"].create({"name": "Drill Leader"})
        member = self.env["hr.employee"].create(
            {"name": "Drill Member", "parent_id": leader.id}
        )
        self.assertEqual(
            leader.action_view_team()["domain"], [("parent_id", "=", leader.id)]
        )
        self.assertEqual(
            member.action_view_assessments()["domain"],
            [("employee_id", "=", member.id)],
        )
        job = self.env["hr.job"].create({"name": "Drill Job"})
        self.assertEqual(
            job.action_view_employees()["domain"], [("job_id", "=", job.id)]
        )

    def test_leader_cannot_read_who_evaluated_him(self):
        leader_user = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_leader_rule",
        )
        leader = self.env["hr.employee"].create(
            {"name": "Rule Leader", "user_id": leader_user.id}
        )
        member = self.env["hr.employee"].create(
            {"name": "Rule Member", "parent_id": leader.id}
        )
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        upward = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": leader.id,
                "respondent_id": member.id,
                "evaluation_type": "upward",
                "state": "done",
            }
        )
        own = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": leader.id,
                "respondent_id": leader.id,
                "evaluation_type": "self",
                "state": "sent",
            }
        )
        self.assertEqual(own.with_user(leader_user).respondent_id, leader)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            upward.with_user(leader_user).read(["respondent_id"])

    def test_adherence_value_per_state(self):
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        base = {
            "questionary_id": self.questionary.id,
            "employee_id": self.employee.id,
            "respondent_id": self.employee.id,
        }
        done = Assessment.create(dict(base, state="done"))
        sent = Assessment.create(dict(base, state="sent"))
        draft = Assessment.create(dict(base, state="draft"))
        self.assertEqual(done.adherence, 100.0)
        self.assertEqual(sent.adherence, 0.0)
        self.assertFalse(draft.adherence)

    def test_summary_self_manager_and_team(self):
        person = self.env["hr.employee"].create({"name": "Summary Person"})
        manager = self.env["hr.employee"].create({"name": "Summary Manager"})
        Assessment = self.env["hr_behavioral_assessment.assessment"]

        def make(evaluation_type, respondent, score):
            assessment = Assessment.create(
                {
                    "questionary_id": self.questionary.id,
                    "employee_id": person.id,
                    "respondent_id": respondent.id,
                    "evaluation_type": evaluation_type,
                    "state": "done",
                }
            )
            assessment.profile_id = self.env["hr_behavioral_assessment.profile"].create(
                {"assessment_id": assessment.id, "overall_score": score}
            )

        make("self", person, 4)
        make("manager", manager, 2)
        for _ in range(3):
            make("upward", self.env["hr.employee"].create({"name": "Up"}), 3)
        person.invalidate_recordset()
        self.assertAlmostEqual(person.behavioral_self_score, 4.0, places=2)
        self.assertAlmostEqual(person.behavioral_manager_score, 2.0, places=2)
        self.assertTrue(person.behavioral_upward_enough)
        self.assertAlmostEqual(person.behavioral_upward_average, 3.0, places=2)

    def _cycle_assessment(self, evaluation_type, respondent, score):
        cycle = self.env["hr_behavioral_assessment.cycle"].search(
            [("name", "=", "Lifecycle cycle")], limit=1
        ) or self.env["hr_behavioral_assessment.cycle"].create(
            {
                "name": "Lifecycle cycle",
                "questionary_ids": [(6, 0, [self.questionary.id])],
            }
        )
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "cycle_id": cycle.id,
                "employee_id": self.employee.id,
                "respondent_id": respondent.id,
                "evaluation_type": evaluation_type,
                "state": "sent",
            }
        )
        return cycle, assessment

    def test_released_cycle_cannot_change(self):
        respondent = self.env["hr.employee"].create({"name": "Cycle Respondent"})
        cycle, assessment = self._cycle_assessment("peers", respondent, 3)
        self.env["hr_behavioral_assessment.answer"].create(
            {"assessment_id": assessment.id, "question_id": self.q1.id, "value": 3}
        )
        cycle.action_close()
        self.assertEqual(cycle.state, "closed")
        with self.assertRaises(UserError):
            self.env["hr_behavioral_assessment.answer"].create(
                {"assessment_id": assessment.id, "question_id": self.q2.id, "value": 2}
            )
        cycle.action_release()
        self.assertEqual(cycle.state, "released")
        self.assertTrue(cycle.release_date)
        with self.assertRaises(UserError):
            assessment.write({"state": "cancelled"})
        with self.assertRaises(UserError):
            assessment.action_compute_profile()

    def test_results_visible_to_evaluator_only_after_release(self):
        leader_user = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user",
            "bha_cycle_leader",
        )
        leader = self.env["hr.employee"].create(
            {"name": "Cycle Leader", "user_id": leader_user.id}
        )
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Visibility cycle"}
        )
        own = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "cycle_id": cycle.id,
                "employee_id": leader.id,
                "respondent_id": leader.id,
                "evaluation_type": "self",
                "state": "sent",
            }
        )
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            own.with_user(leader_user).read(["respondent_id"])
        cycle.write({"state": "closed"})
        cycle.action_release()
        self.assertEqual(own.with_user(leader_user).respondent_id, leader)

    def test_results_table_after_release(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Table cycle", "questionary_ids": [(6, 0, [self.questionary.id])]}
        )
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        Profile = self.env["hr_behavioral_assessment.profile"]

        def make(person, evaluation_type, respondent, score):
            assessment = Assessment.create(
                {
                    "questionary_id": self.questionary.id,
                    "cycle_id": cycle.id,
                    "employee_id": person.id,
                    "respondent_id": respondent.id,
                    "evaluation_type": evaluation_type,
                    "state": "done",
                }
            )
            assessment.profile_id = Profile.create(
                {"assessment_id": assessment.id, "overall_score": score}
            )

        few = self.env["hr.employee"].create({"name": "Few Team"})
        full = self.env["hr.employee"].create({"name": "Full Team"})
        make(few, "self", few, 4)
        make(few, "upward", self.env["hr.employee"].create({"name": "Few A"}), 2)
        make(few, "upward", self.env["hr.employee"].create({"name": "Few B"}), 4)
        make(full, "self", full, 4)
        for name, score in [("Full A", 2), ("Full B", 4), ("Full C", 3)]:
            make(full, "upward", self.env["hr.employee"].create({"name": name}), score)
        cycle.action_close()
        cycle.action_release()

        few.invalidate_recordset()
        row = few.behavioral_result_ids
        self.assertEqual(len(row), 1)
        self.assertAlmostEqual(row.self_score, 4.0, places=2)
        self.assertEqual(row.team_count, 2)
        self.assertFalse(row.team_score)

        full.invalidate_recordset()
        row = full.behavioral_result_ids
        self.assertEqual(row.team_count, 3)
        self.assertAlmostEqual(row.team_score, 3.0, places=2)

    def test_every_internal_user_is_an_evaluator(self):
        user = self.env["res.users"].create(
            {
                "name": "Plain Internal",
                "login": "bha_plain_internal",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.assertTrue(
            user.has_group(
                "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_user"
            )
        )
        self.assertFalse(
            user.has_group(
                "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_manager"
            )
        )

    def test_peer_assessments_not_listed_by_name(self):
        target = self.env["hr.employee"].create({"name": "Listed Person"})
        peer = self._peer_assessment(target, 3)
        self.assertNotIn(peer, target.behavioral_direct_assessment_ids)

    def test_manager_can_create_assessment(self):
        manager = self._make_user(
            "escodoo_hr_behavioral_assessment.group_hr_behavioral_assessment_manager",
            "bha_manager",
        )
        assessment = (
            self.env["hr_behavioral_assessment.assessment"]
            .with_user(manager)
            .create(
                {
                    "questionary_id": self.questionary.id,
                    "employee_id": self.employee.id,
                }
            )
        )
        self.assertTrue(assessment)

    def test_send_emails_respondent(self):
        respondent = self.env["hr.employee"].create(
            {"name": "Mail Person", "work_email": "respondent@example.com"}
        )
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": respondent.id,
            }
        )
        assessment.action_send()
        self.assertEqual(assessment.state, "sent")
        mail = self.env["mail.mail"].search(
            [
                ("model", "=", "hr_behavioral_assessment.assessment"),
                ("res_id", "=", assessment.id),
            ]
        )
        self.assertEqual(mail.email_to, "respondent@example.com")
        self.assertIn(f"/my/assessments/{assessment.id}", mail.body_html)

    def test_resend_invitation_keeps_state(self):
        respondent = self.env["hr.employee"].create(
            {"name": "Resend Person", "work_email": "resend@example.com"}
        )
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": respondent.id,
            }
        )
        assessment.action_send()
        with patch.object(type(self.env["mail.mail"]), "send", autospec=True) as sent:
            assessment.action_resend_invitation()
        sent.assert_called_once()
        self.assertEqual(assessment.state, "sent")

    def test_self_assessment_uses_its_own_template(self):
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        self_assessment = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": self.employee.id,
                "evaluation_type": "self",
            }
        )
        manager_assessment = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": self.employee.id,
                "evaluation_type": "manager",
            }
        )
        self.assertEqual(
            self_assessment._invitation_template(),
            self.env.ref(
                "escodoo_hr_behavioral_assessment.mail_template_assessment_self"
            ),
        )
        self.assertEqual(
            manager_assessment._invitation_template(),
            self.env.ref(
                "escodoo_hr_behavioral_assessment.mail_template_assessment_invitation"
            ),
        )

    def test_cycle_adherence_per_questionary(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {
                "name": "Adherence cycle",
                "questionary_ids": [(6, 0, [self.questionary.id])],
            }
        )
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        for index, state in enumerate(["done", "sent"]):
            member = self.env["hr.employee"].create({"name": f"Adh {index}"})
            Assessment.create(
                {
                    "questionary_id": self.questionary.id,
                    "employee_id": member.id,
                    "respondent_id": member.id,
                    "evaluation_type": "self",
                    "cycle_id": cycle.id,
                    "state": state,
                }
            )
        cycle.invalidate_recordset()
        self.assertIn("50.0", cycle.adherence_html)
        self.assertEqual(cycle.adherence_rate, 50.0)
        self.assertIn(self.questionary.name, cycle.adherence_html)

    def test_questions_grouped_by_questionary_and_topic(self):
        Question = self.env["hr_behavioral_assessment.question"]
        found = Question.search([("questionary_id", "=", self.questionary.id)])
        self.assertIn(self.q1, found)
        self.assertIn(self.q3, found)
        self.assertEqual(self.q1.topic_weight, self.topic.weight)

    def _new_assessment(self, employee, **vals):
        values = {
            "questionary_id": self.questionary.id,
            "employee_id": employee.id,
            "respondent_id": employee.id,
            "evaluation_type": "self",
        }
        values.update(vals)
        return self.env["hr_behavioral_assessment.assessment"].create(values)

    def test_done_and_cancel_actions(self):
        person = self.env["hr.employee"].create({"name": "Done Cancel"})
        assessment = self._new_assessment(person, state="sent")
        assessment.action_done()
        self.assertEqual(assessment.state, "done")
        assessment.action_cancel()
        self.assertEqual(assessment.state, "cancelled")

    def test_older_assessment_is_not_the_last_one(self):
        person = self.env["hr.employee"].create({"name": "Older One"})
        older = self._new_assessment(
            person, state="done", date_done="2026-01-10 10:00:00"
        )
        newer = self._new_assessment(
            person, state="done", date_done="2026-06-10 10:00:00"
        )
        not_last = self.env["hr_behavioral_assessment.assessment"].search(
            [("is_last", "=", False), ("employee_id", "=", person.id)]
        )
        self.assertEqual(not_last, older)
        self.assertTrue(newer.is_last)

    def test_closed_cycle_blocks_answers(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Closed later", "questionary_ids": [(6, 0, [self.questionary.id])]}
        )
        person = self.env["hr.employee"].create({"name": "Closed Person"})
        assessment = self._new_assessment(person, cycle_id=cycle.id, state="sent")
        answer = self.env["hr_behavioral_assessment.answer"].create(
            {"assessment_id": assessment.id, "question_id": self.q1.id, "value": 1}
        )
        cycle.sudo().write({"state": "closed"})
        with self.assertRaises(UserError):
            answer.write({"value": 2})
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self.env["hr_behavioral_assessment.answer"].create(
                {"assessment_id": assessment.id, "question_id": self.q3.id, "value": 1}
            )

    def test_cycle_actions_and_state_checks(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Actions", "questionary_ids": [(6, 0, [self.questionary.id])]}
        )
        result = cycle.action_view_adherence()
        self.assertEqual(result["res_model"], "hr_behavioral_assessment.assessment")
        self.assertEqual(result["domain"][0], ("cycle_id", "=", cycle.id))
        person = self.env["hr.employee"].create({"name": "No Mail"})
        self._new_assessment(person, cycle_id=cycle.id, state="draft")
        notice = cycle.action_send_drafts()
        self.assertIn("params", notice)
        cycle.sudo().write({"state": "closed"})
        with self.assertRaises(UserError):
            cycle.action_generate_assessments()
        with self.assertRaises(UserError):
            cycle.action_send_drafts()

    def test_scale_and_topic_constraints(self):
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env["hr_behavioral_assessment.scale"].create(
                {"name": "Bad", "min_value": 4, "max_value": 4}
            )
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.env["hr_behavioral_assessment.topic"].create(
                {
                    "name": "Negative",
                    "questionary_id": self.questionary.id,
                    "weight": -5,
                }
            )

    def test_profile_without_weights_and_without_answers(self):
        questionary = self.env["hr_behavioral_assessment.questionary"].create(
            {"name": "Zero weight", "scale_id": self.scale.id}
        )
        topic = self.env["hr_behavioral_assessment.topic"].create(
            {"name": "Zero", "questionary_id": questionary.id, "weight": 0}
        )
        question = self.env["hr_behavioral_assessment.question"].create(
            {"text": "Zero question", "topic_id": topic.id}
        )
        person = self.env["hr.employee"].create({"name": "Zero Weight Person"})
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {"questionary_id": questionary.id, "employee_id": person.id}
        )
        self.env["hr_behavioral_assessment.answer"].create(
            {"assessment_id": assessment.id, "question_id": question.id, "value": 4}
        )
        assessment.action_compute_profile()
        self.assertEqual(assessment.profile_id.overall_score, 4.0)
        empty_person = self.env["hr.employee"].create({"name": "Nothing Answered"})
        empty = self.env["hr_behavioral_assessment.assessment"].create(
            {"questionary_id": self.questionary.id, "employee_id": empty_person.id}
        )
        empty.action_compute_profile()
        self.assertEqual(empty.profile_id.overall_score, 0.0)

    def test_pairs_for_each_evaluation_type(self):
        self.questionary.write(
            {
                "evaluate_self": True,
                "evaluate_manager": True,
                "evaluate_upward": True,
                "evaluate_peers": True,
            }
        )
        Employee = self.env["hr.employee"]
        manager = Employee.create({"name": "Pair Manager"})
        member = Employee.create({"name": "Pair Member", "parent_id": manager.id})
        peer = Employee.create({"name": "Pair Peer", "parent_id": manager.id})
        pairs = self.questionary._evaluation_pairs()
        self.assertIn((member, member, "self"), pairs)
        self.assertIn((member, manager, "manager"), pairs)
        self.assertIn((manager, member, "upward"), pairs)
        self.assertIn((member, peer, "peers"), pairs)

    def test_released_domain_for_managers_is_open(self):
        self.assertEqual(released_domain(True), [])
        self.assertEqual(
            released_domain(False)[-1], ("cycle_id.state", "=", "released")
        )

    def test_cycle_adherence_column_and_html(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {
                "name": "Adherence column",
                "questionary_ids": [(6, 0, [self.questionary.id])],
            }
        )
        person = self.env["hr.employee"].create({"name": "Column Person"})
        self._new_assessment(person, cycle_id=cycle.id, state="done")
        cycle.invalidate_recordset()
        self.assertEqual(cycle.adherence_rate, 100.0)
        self.assertIn("100.0", cycle.adherence_html)

    def test_send_drafts_mails_sendable_drafts(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Send drafts", "questionary_ids": [(6, 0, [self.questionary.id])]}
        )
        respondent = self.env["hr.employee"].create(
            {"name": "Draft Respondent", "work_email": "draft@example.com"}
        )
        draft = self._new_assessment(
            respondent, cycle_id=cycle.id, respondent_id=respondent.id, state="draft"
        )
        result = cycle.action_send_drafts()
        self.assertIn("params", result)
        self.assertEqual(draft.state, "sent")

    def test_resend_requires_respondent_email(self):
        person = self.env["hr.employee"].create({"name": "No Mail Resend"})
        assessment = self._new_assessment(person, state="sent")
        with self.assertRaises(UserError):
            assessment.action_resend_invitation()

    def test_explicit_name_is_kept(self):
        person = self.env["hr.employee"].create({"name": "Named Person"})
        assessment = self._new_assessment(person, name="ASSESS/CUSTOM")
        self.assertEqual(assessment.name, "ASSESS/CUSTOM")

    def test_pairs_skip_employee_without_manager(self):
        self.questionary.write({"evaluate_manager": True, "evaluate_peers": True})
        loner = self.env["hr.employee"].create({"name": "No Manager At All"})
        pairs = self.questionary._evaluation_pairs()
        self.assertFalse([pair for pair in pairs if pair[0] == loner])

    def test_cycle_without_questionary_and_assessment_count(self):
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Empty cycle"}
        )
        self.assertIn("<p>", cycle.adherence_html)
        person = self.env["hr.employee"].create({"name": "Counted Person"})
        self._new_assessment(person, cycle_id=cycle.id, state="sent")
        cycle.invalidate_recordset()
        self.assertEqual(cycle.assessment_count, 1)

    def test_pairs_respect_each_flag(self):
        self.questionary.write(
            {
                "evaluate_self": True,
                "evaluate_manager": False,
                "evaluate_upward": False,
                "evaluate_peers": False,
            }
        )
        Employee = self.env["hr.employee"]
        manager = Employee.create({"name": "Flag Manager"})
        member = Employee.create({"name": "Flag Member", "parent_id": manager.id})
        pairs = self.questionary._evaluation_pairs()
        self.assertIn((member, member, "self"), pairs)
        self.assertFalse([pair for pair in pairs if pair[2] != "self"])

    def test_send_requires_respondent_email(self):
        respondent = self.env["hr.employee"].create({"name": "No Mail"})
        assessment = self.env["hr_behavioral_assessment.assessment"].create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": self.employee.id,
                "respondent_id": respondent.id,
            }
        )
        with self.assertRaises(UserError):
            assessment.action_send()
        self.assertEqual(assessment.state, "draft")

    def test_generate_assessments_by_type(self):
        analyst = self.env["hr.job"].create({"name": "Analyst Gen"})
        manager_job = self.env["hr.job"].create({"name": "Manager Gen"})
        boss = self.env["hr.employee"].create(
            {"name": "Boss Gen", "job_id": manager_job.id}
        )
        ana1 = self.env["hr.employee"].create(
            {"name": "Ana One", "job_id": analyst.id, "parent_id": boss.id}
        )
        ana2 = self.env["hr.employee"].create(
            {"name": "Ana Two", "job_id": analyst.id, "parent_id": boss.id}
        )
        questionary = self.env["hr_behavioral_assessment.questionary"].create(
            {
                "name": "Analysts",
                "scale_id": self.scale.id,
                "job_ids": [(6, 0, [analyst.id])],
                "evaluate_self": True,
                "evaluate_manager": True,
                "evaluate_upward": True,
                "evaluate_peers": True,
            }
        )
        cycle = self.env["hr_behavioral_assessment.cycle"].create(
            {"name": "Test cycle", "questionary_ids": [(6, 0, [questionary.id])]}
        )
        cycle.action_generate_assessments()
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        ours = (boss | ana1 | ana2).ids
        created = Assessment.search(
            [("questionary_id", "=", questionary.id), ("employee_id", "in", ours)]
        )
        got = {
            (a.employee_id.id, a.respondent_id.id, a.evaluation_type) for a in created
        }
        # Boss cannot answer (job not allowed), so manager/self-for-boss are skipped.
        expected = {
            (ana1.id, ana1.id, "self"),
            (ana2.id, ana2.id, "self"),
            (ana1.id, boss.id, "manager"),
            (ana2.id, boss.id, "manager"),
            (boss.id, ana1.id, "upward"),
            (boss.id, ana2.id, "upward"),
            (ana1.id, ana2.id, "peers"),
            (ana2.id, ana1.id, "peers"),
        }
        expected -= {
            (ana1.id, boss.id, "manager"),
            (ana2.id, boss.id, "manager"),
        }
        self.assertEqual(got, expected)
        total = Assessment.search_count([("questionary_id", "=", questionary.id)])
        cycle.action_generate_assessments()
        self.assertEqual(
            Assessment.search_count([("questionary_id", "=", questionary.id)]), total
        )

    @mute_logger("odoo.sql_db")
    def test_question_must_belong_to_topic(self):
        # topic_id is required, so the database rejects a question without one.
        with self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env["hr_behavioral_assessment.question"].create({"text": "No topic"})

    def test_topic_weights_cannot_exceed_100(self):
        with self.assertRaises(ValidationError):
            self.env["hr_behavioral_assessment.topic"].create(
                {
                    "name": "Too much",
                    "questionary_id": self.questionary.id,
                    "weight": 10,
                }
            )

    def _make_consent(self, content, blocking=True):
        return self.env["hr_behavioral_assessment.consent"].create(
            {"name": "Termo", "content": content, "blocking": blocking}
        )

    def test_consent_term_can_be_non_blocking(self):
        self.questionary.consent_id = self._make_consent("<p>Opcional</p>", False)
        self.assertFalse(self.questionary.consent_id.blocking)
        self.assertTrue(self.assessment._consent_pending())

    def test_consent_term_is_reused_by_questionaries(self):
        term = self._make_consent("<p>Compartilhado</p>")
        other = self.env["hr_behavioral_assessment.questionary"].create(
            {"name": "Outro questionário", "consent_id": term.id}
        )
        self.questionary.consent_id = term
        self.assertEqual(term.questionary_ids, self.questionary | other)

    def test_consent_pending_until_accepted(self):
        self.assertFalse(self.assessment._consent_pending())
        self.consent = self._make_consent("<p>Termo de teste</p>")
        self.questionary.consent_id = self.consent
        self.assertTrue(self.consent.blocking)
        self.assertTrue(self.assessment._consent_pending())
        self.assessment._accept_consent()
        self.assertFalse(self.assessment._consent_pending())
        self.assertTrue(self.assessment.consent_date)
        self.assertEqual(self.assessment.consent_term_snapshot, self.consent.content)

    def test_consent_asked_again_when_term_changes(self):
        self.consent = self._make_consent("<p>Versão 1</p>")
        self.questionary.consent_id = self.consent
        self.assessment._accept_consent()
        self.consent.content = "<p>Versão 2</p>"
        self.assertTrue(self.assessment._consent_pending())
        self.assessment._accept_consent()
        self.assertEqual(self.assessment.consent_term_snapshot, "<p>Versão 2</p>")
        self.assertFalse(self.assessment._consent_pending())

    def test_accept_keeps_first_acceptance_when_nothing_changed(self):
        self.consent = self._make_consent("<p>Termo fixo</p>")
        self.questionary.consent_id = self.consent
        self.assessment._accept_consent()
        first_date = self.assessment.consent_date
        self.assessment._accept_consent()
        self.assertEqual(self.assessment.consent_date, first_date)

    def test_no_term_means_no_consent_needed(self):
        self.assertFalse(self.questionary.consent_id)
        self.assertFalse(self.assessment._consent_pending())

    def test_last_assessment_per_employee_and_type(self):
        employee = self.env["hr.employee"].create({"name": "Last Person"})
        Assessment = self.env["hr_behavioral_assessment.assessment"]
        older = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": employee.id,
                "respondent_id": employee.id,
                "evaluation_type": "self",
                "state": "done",
                "date_done": "2026-01-10 10:00:00",
            }
        )
        newer = Assessment.create(
            {
                "questionary_id": self.questionary.id,
                "employee_id": employee.id,
                "respondent_id": employee.id,
                "evaluation_type": "self",
                "state": "done",
                "date_done": "2026-06-10 10:00:00",
            }
        )
        self.assertFalse(older.is_last)
        self.assertTrue(newer.is_last)
        last = Assessment.search(
            [("is_last", "=", True), ("employee_id", "=", employee.id)]
        )
        self.assertEqual(last, newer)
