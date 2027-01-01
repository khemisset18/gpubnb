import unittest
from unittest import mock

from gpubnb_flow import LEAST, MOST, START, Effort, Flow, Still


def play(link_kbit: float, seconds: float, flow: Flow, distance: float = 0.08, fps: int = 30):
    """A link that carries link_kbit; what is too much waits in line. Returns the last waits and flows."""
    waiting, history, start = 0.0, [], max(0.0, flow.changed_at) + 1
    for picture in range(int(seconds * fps)):
        waiting = max(0.0, waiting + flow.kbit / fps - link_kbit / fps)
        flow.shown(distance + waiting / link_kbit, start + picture / fps)
        history.append((waiting / link_kbit, flow.kbit))
    return history[len(history) // 2:]


class FlowTests(unittest.TestCase):
    def test_a_slow_link_stays_almost_full_and_never_late(self):
        for link in (1000, 2500, 8000):
            half = play(link, 60, Flow())
            self.assertLess(max(wait for wait, _ in half), 0.2, link)
            self.assertGreater(sum(kbit for _, kbit in half) / len(half), link * 0.85, link)

    def test_a_fast_link_reaches_the_best_picture(self):
        self.assertEqual(play(20000, 60, Flow())[-1][1], MOST)

    def test_a_link_that_becomes_slow_is_followed(self):
        flow = Flow()
        play(20000, 60, flow)
        self.assertLess(play(1500, 40, flow)[-1][0], 0.4)

    def test_the_picture_comes_back_soon_after_a_blockage(self):
        flow = Flow()
        play(8000, 60, flow)
        play(300, 5, flow)
        play(8000, 12, flow)
        self.assertGreater(flow.kbit, 6000)

    def test_no_line_of_pictures_forms_while_the_coder_is_slow_to_obey(self):
        flow = Flow()
        self.assertFalse(flow.crowded(5))  # nothing shown yet: the distance is unknown
        flow.shown(0.05, 1.0)
        self.assertFalse(flow.crowded(0.12))
        self.assertTrue(flow.crowded(0.2))

    def test_a_busy_computer_leaves_vp9_for_two_minutes_and_a_calm_one_keeps_it(self):
        effort, now = Effort(), 100.0
        def play_pictures(cost, seconds):
            nonlocal now
            end = now + seconds
            while now < end:
                effort.took(cost, now)
                now += 0.03
            with mock.patch("gpubnb_flow.time.monotonic", return_value=now):
                return effort.too_much
        self.assertFalse(play_pictures(0.012, 60))
        self.assertFalse(play_pictures(0.035, 3))  # a short effort, as when a game loads
        self.assertFalse(play_pictures(0.012, 10))
        self.assertTrue(play_pictures(0.035, 10))
        with mock.patch("gpubnb_flow.time.monotonic", return_value=now + 121):
            self.assertFalse(effort.too_much)

    def test_a_phone_that_gives_pictures_in_bunches_is_not_taken_for_a_full_link(self):
        """Measured on 1 January 2027: pictures held for 140 ms kept a link of 6 Mbit/s at 1.2 Mbit/s and 30 pictures a second."""
        flow, waiting = Flow(), 0.0
        for picture in range(60 * 30):
            now = picture / 30
            waiting = max(0.0, waiting + (flow.kbit - 6000) / 30)
            arrives = now + 0.025 + waiting / 6000
            opens = max(arrives, (arrives // 0.14) * 0.14 + 0.126)  # the phone gives them 14 ms out of 140
            flow.shown(opens + 0.025 - now, now)
        self.assertGreater(flow.kbit, 4000)
        self.assertLess(waiting / 6000, 0.2)

    def test_the_choice_of_the_renter_is_a_limit_and_still_follows_the_link(self):
        flow = Flow()
        flow.choose(15000)
        self.assertEqual(play(40000, 60, flow)[-1][1], 15000)
        self.assertLess(play(6000, 40, flow)[-1][1], 8000)
        self.assertEqual(flow.choose(3000), 3000)
        self.assertEqual(play(40000, 30, flow)[-1][1], 3000)
        flow.choose(0)
        self.assertEqual(play(40000, 60, flow)[-1][1], MOST)

    def test_limits(self):
        flow = Flow()
        self.assertEqual(flow.kbit, START)
        for step in range(100):
            flow.shown(0.05 if step == 0 else 5.0, float(step + 1))
        self.assertEqual(flow.kbit, LEAST)

    def test_a_new_screen_leaves_at_once_and_the_same_one_is_not_sent_twice(self):
        still = Still()
        self.assertEqual([still.send(changed, at / 60) for at, changed in enumerate([True, False, True, False, True])],
                         [True, False, True, False, True])

    def test_a_screen_that_stays_gets_sharper_then_rests(self):
        still = Still()
        times = [at / 60 for at in range(600) if still.send(at == 0, at / 60)]
        self.assertGreater(sum(at < 2 for at in times), 20)
        self.assertLessEqual(sum(at >= 2.1 for at in times), 8)
        self.assertGreater(times[-1], 8)


if __name__ == "__main__":
    unittest.main()
