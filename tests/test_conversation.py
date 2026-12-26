"""Edge cases beyond the 300 samples."""
from datetime import datetime, timedelta

from django.utils import timezone

from rescue import clock
from rescue.models import BrandConfig, Conversation
from rescue.services import orchestrator, worker
from rescue.simulation.scoring import MONDAY

from .base import RescueTestCase


def ist(day, hour):
    return timezone.make_aware(datetime(2026, 12, day, hour, 0))


class ReattemptTests(RescueTestCase):
    def test_nothing_is_written_before_the_yes(self):
        _, replies = self.talk("tomorrow evening")
        self.assertIn("Is that correct", replies[-1])
        self.assertEqual(self.booked(), 0)

    def test_day_then_slot(self):
        self.talk("kal", "shaam", "haan", language="hinglish")
        self.assertEqual(self.state()["next_attempt"], {"date": "2026-12-22", "slot": "evening"})

    def test_sunday_offers_monday(self):
        with clock.freeze(ist(25, 10)):  # Friday
            _, replies = self.talk("day after tomorrow evening", "yes")
        self.assertIn("Sunday", replies[0])
        self.assertEqual(self.state()["next_attempt"], {"date": "2026-12-28", "slot": "evening"})

    def test_too_far_offers_the_last_day(self):
        _, replies = self.talk("next week morning", "yes")
        self.assertIn("3 days", replies[0])
        self.assertEqual(self.state()["next_attempt"]["date"], "2026-12-24")

    def test_slot_that_has_passed_today(self):
        with clock.freeze(ist(21, 21)):
            _, replies = self.talk("today evening")
        self.assertIn("already passed", replies[0])
        self.assertIn("tomorrow", replies[0])

    def test_change_after_booking_needs_a_new_yes(self):
        _, replies = self.talk("tomorrow evening", "yes", "actually make it thursday morning")
        self.assertEqual(self.state()["next_attempt"]["slot"], "evening")
        self.assertIn("Is that correct", replies[-1])

    def test_asking_again_for_the_same_slot_does_not_rebook(self):
        self.talk("tomorrow evening", "yes", "tomorrow evening", "yes", "ok thanks")
        self.assertEqual(self.booked(), 1)

    def test_hindi_kal_means_yesterday_with_a_past_verb(self):
        self.talk("kal ghar pe nahi tha, parso subah bhej do", "haan", language="hinglish")
        self.assertEqual(self.state()["next_attempt"], {"date": "2026-12-23", "slot": "morning"})

    def test_yes_after_midnight_is_checked_again(self):
        conversation, _ = self.talk("today evening")
        with clock.freeze(ist(22, 9)):
            replies = orchestrator.receive(conversation.pk, "yes")
        self.assertEqual(self.booked(), 0)
        self.assertIn("passed", replies[0])


class OtherOutcomeTests(RescueTestCase):
    def test_unserviceable_pincode_is_refused_before_writing(self):
        _, replies = self.talk("Flat 1, MG Road, near SBI ATM, 999999", reason="ADDRESS_ISSUE")
        self.assertIn("do not deliver to pincode 999999", replies[0])
        self.assertEqual(self.tms.events("DLVT1", "ADDRESS_UPDATED"), [])

    def test_address_in_pieces(self):
        self.talk("my address is wrong", "Flat 9, Rose Villa, FC Road", "opposite Vaishali hotel", "411021", "yes")
        self.assertEqual(self.state()["address"], {"line1": "Flat 9, Rose Villa, FC Road", "landmark": "Vaishali hotel", "city": "Pune", "pincode": "411021"})

    def test_address_and_slot_in_one_message(self):
        self.talk("Flat 9, Rose Villa, FC Road, near Vaishali hotel, 411021. deliver tomorrow evening", "yes")
        self.assertEqual(self.state()["address"]["pincode"], "411021")
        self.assertEqual(self.state()["next_attempt"], {"date": "2026-12-22", "slot": "evening"})

    def test_booking_is_not_made_if_the_address_was_rejected(self):
        conversation, _ = self.talk("Flat 9, Rose Villa, FC Road, near Vaishali hotel, 411021. deliver tomorrow evening")
        self.tms._apply = lambda shipment, action, body: "NOT_SERVICEABLE"
        orchestrator.receive(conversation.pk, "yes")
        self.assertEqual(self.booked(), 0)

    def test_refusal_then_change_of_mind(self):
        self.talk("I don't want it", "ok fine bring it tomorrow morning", "yes")
        self.assertEqual(self.state()["status"], "REATTEMPT_SCHEDULED")

    def test_no_to_the_return_question_does_not_return(self):
        self.talk("cancel it", "no")
        self.assertEqual(self.state()["status"], "NDR")

    def test_nobody_came_is_recorded(self):
        conversation, replies = self.talk("nobody came to my house! I was home all day")
        self.assertTrue(conversation.no_attempt_claimed)
        self.assertIn("sorry", replies[0].lower())

    def test_ok_after_a_hand_over_waits_for_the_person(self):
        for number, ok in enumerate(("ok", "thanks", "theek hai", "ok i will wait")):
            conversation, said = self.talk("I want to talk to a human", ok, awb=f"DLVW{number}", phone=f"900000001{number}")
            self.assertTrue(conversation.needs_human, ok)
            self.assertRegex(said[-1], "will reply here|yahin reply karega", ok)

    def test_ok_after_a_hand_over_does_not_confirm_the_old_plan(self):
        conversation, _ = self.talk("tomorrow evening", "I want to talk to a human", "ok", "ok")
        self.assertEqual(self.booked(), 0)
        self.assertTrue(conversation.needs_human)

    def test_a_new_plan_after_a_hand_over_still_works(self):
        self.talk("I want to talk to a human", "ok", "tomorrow evening", "yes")
        self.assertEqual(self.booked(), 1)

    def test_asking_for_a_person(self):
        conversation, _ = self.talk("I want to talk to a manager")
        self.assertTrue(conversation.needs_human)

    def test_language_switch(self):
        _, replies = self.talk("tomorrow evening", "नहीं, परसों सुबह")
        self.assertIn("सुबह", replies[-1])

    def test_action_the_brand_does_not_allow_goes_to_the_desk(self):
        BrandConfig.objects.create(name="boAt", allowed_actions=["reattempt", "address"], languages=["en"])
        conversation, _ = self.talk("I never ordered this, cancel")
        self.assertTrue(conversation.needs_human)
        self.assertEqual(self.state()["status"], "NDR")

    def test_restarting_does_not_greet_twice(self):
        conversation, _ = self.talk()
        again = orchestrator.start(conversation.shipment)
        self.assertEqual((again.pk, again.messages.count()), (conversation.pk, 1))


class SilenceTests(RescueTestCase):
    def run_worker(self, minutes):
        with clock.freeze(MONDAY + timedelta(minutes=minutes)):
            worker.remind_silent()
            worker.hand_over_silent()

    def test_one_reminder_then_the_desk(self):
        conversation, _ = self.talk()
        for minutes in (10, 50, 60, 100, 200, 300):
            self.run_worker(minutes)
        conversation.refresh_from_db()
        self.assertEqual(conversation.messages.count(), 2)
        self.assertEqual(conversation.status, Conversation.HUMAN)

    def test_no_reminder_at_night(self):
        conversation, _ = self.talk()
        self.run_worker(60 * 13)  # 23:00
        self.assertEqual(conversation.messages.count(), 1)

    def test_no_reminder_after_a_resolution(self):
        conversation, _ = self.talk("tomorrow evening", "yes")
        before = conversation.messages.count()
        self.run_worker(300)
        self.assertEqual(conversation.messages.count(), before)


class ConsentInContextTests(RescueTestCase):
    ADDRESS = "Flat 302, Green Heights, Baner Road, near D-Mart, 411045"

    def test_waiting_for_the_family_writes_nothing(self):
        conversation, replies = self.talk("tomorrow evening", "ok let me ask my wife and confirm")
        self.assertEqual(self.booked(), 0)
        self.assertIn("Nothing is booked yet", replies[-1])
        orchestrator.receive(conversation.pk, "yes she is fine with it")
        self.assertEqual(self.booked(), 1)

    def test_yes_with_a_wish_reaches_the_courier(self):
        self.talk("tomorrow evening", "yes but call me before coming")
        self.assertIn("call before delivery", self.tms.notes[-1])

    def test_yes_after_what_should_i_correct_does_not_save_the_old_address(self):
        conversation, replies = self.talk(self.ADDRESS, "no, that is wrong", "yes", reason="ADDRESS_ISSUE")
        self.assertEqual(self.tms.events("DLVT1", "ADDRESS_UPDATED"), [])
        self.assertIn("Flat 302", replies[-1])

    def test_correcting_one_number(self):
        self.talk(self.ADDRESS, "no, 302 is wrong, it is 203", "yes", reason="ADDRESS_ISSUE")
        self.assertEqual(self.state()["address"]["line1"], "Flat 203, Green Heights, Baner Road")

    def test_a_question_at_the_confirm_step_is_answered_not_taken_as_yes(self):
        _, replies = self.talk("tomorrow evening", "ok who is this?")
        self.assertEqual(self.booked(), 0)
        self.assertIn("This is Dellivery", replies[-1])

    def test_an_address_failure_is_not_solved_by_a_time_alone(self):
        _, replies = self.talk("come tomorrow evening", reason="ADDRESS_ISSUE")
        self.assertIn("pincode", replies[-1])
        self.assertEqual(self.booked(), 0)

    def test_old_address_is_right_after_all(self):
        self.talk("come tomorrow evening", "address is correct", "yes", reason="ADDRESS_ISSUE")
        self.assertEqual(self.booked(), 1)

    def test_three_rounds_without_progress_get_a_person(self):
        conversation, _ = self.talk("qwer", "zxcv", "asdf")
        self.assertTrue(conversation.needs_human)


class LifeAfterBookingTests(RescueTestCase):
    def test_a_second_failure_is_contacted_again_and_not_counted_as_rescued(self):
        first, _ = self.talk("tomorrow evening", "yes")
        later = MONDAY + timedelta(days=2)
        with clock.freeze(later):
            self.tms.fail_again("DLVT1")
            worker.poll_feed()
            worker.open_conversations()
        first.refresh_from_db()
        self.assertTrue(first.failed_again)
        self.assertEqual(Conversation.objects.count(), 2)

    def test_already_booked_shipment_is_not_asked_to_book(self):
        shipment = self.shipment()
        self.tms._apply(self.state(), "reattempt", {"date": "2026-12-22", "slot": "evening"})
        text = orchestrator.start(shipment).messages.get().text
        self.assertIn("booked tomorrow", text)

    def test_wanting_a_returned_parcel_back_needs_a_person(self):
        conversation, _ = self.talk("I don't want it", "yes", "sorry, please bring it tomorrow evening")
        self.assertTrue(conversation.needs_human)
        self.assertEqual(self.booked(), 0)


class StraightAnswerTests(RescueTestCase):
    """Say what was asked, promise only what happens, and admit what we cannot do."""

    def test_each_question_gets_its_own_answer(self):
        conversation, _ = self.talk()
        item, amount = conversation.shipment.item, str(conversation.shipment.cod_amount)
        order, price, scam = (orchestrator.receive(conversation.pk, q)[0] for q in ("what did I order?", "how much do I have to pay?", "is this a scam?"))
        self.assertIn(item, order)
        self.assertNotIn("OTP", order)
        self.assertIn(f"₹{amount}", price)
        self.assertNotIn(item, price)
        self.assertIn("OTP", scam)
        self.assertNotIn(amount, scam)
        for reply in (order, price, scam):
            self.assertNotIn("could not reach you", reply)  # the opener is not repeated

    def test_a_prepaid_customer_is_not_asked_for_cash(self):
        conversation, _ = self.talk("send me the upi link", "yes", reason="COD_NOT_READY")
        self.assertNotIn("in cash", orchestrator.receive(conversation.pk, "how much do I have to pay?")[0])

    def test_nobody_came_promises_nothing_and_reaches_the_courier(self):
        _, replies = self.talk("nobody came to my house!", "tomorrow evening", "yes")
        self.assertNotIn("reported", replies[0])
        self.assertIn("nobody came", self.tms.notes[-1])

    def test_nine_pm_is_not_possible(self):
        for number, (text, language, word) in enumerate((
            ("can you deliver at 9pm", "en", "4 to 8"), ("raat 9 baje aana", "hinglish", "4 se 8"),
            ("रात 9 बजे आना", "hi", "4 से 8"), ("ராத்திரி 9 மணிக்கு வாங்க", "ta", "4 முதல் 8"),
        )):
            _, replies = self.talk(text, awb=f"DLVN{number}", phone=f"900000002{number}", language=language)
            self.assertIn(word, replies[0], text)

    def test_seven_am_is_not_possible(self):
        self.assertIn("9 to 12", self.talk("come tomorrow at 7 am")[1][0])

    def test_hours_we_can_do_are_not_refused(self):
        for number, text in enumerate(("tomorrow 7 pm", "tomorrow before 9 pm", "the courier came at 9 pm yesterday", "tomorrow after 10 am")):
            _, replies = self.talk(text, awb=f"DLVH{number}", phone=f"900000003{number}")
            self.assertNotIn("we cannot come", replies[0], text)

    def test_yes_with_nine_pm_is_not_a_yes_to_the_evening_slot(self):
        _, replies = self.talk("tomorrow evening", "yes, 9pm")
        self.assertEqual(self.booked(), 0)
        self.assertIn("cannot come later", replies[-1])
