from laptop_guard.config import DetectionConfig
from laptop_guard.looking import LookJudge, LookTracker, is_looking
from laptop_guard.vision import Face

CFG = DetectionConfig()


def face(yaw=0.0, pitch=0.0, x=200, w=80):
    return Face(x, 100, w, w, w / 640, 0.9, yaw, pitch)


def looks(frames, step=0.2):
    """Feeds one list of faces per frame; returns the times at which somebody was 'looking'."""
    tracker, hits = LookTracker(), []
    for i, faces in enumerate(frames):
        now = 100 + i * step
        if any(is_looking(p, CFG) for p in tracker.update(faces, now, CFG)):
            hits.append(round(i * step, 1))
    return hits


def test_steady_look_triggers_only_after_the_limit():
    assert looks([[face()]] * 12)[0] == 1.6


def test_short_look_does_not_trigger():
    assert looks([[face()]] * 7 + [[]] * 10) == []


def test_turned_head_does_not_trigger():
    assert looks([[face(yaw=26)]] * 20) == []
    assert looks([[face(yaw=-26)]] * 20) == []
    assert looks([[face(pitch=26)]] * 20) == []


def test_angle_at_the_limit_counts():
    assert looks([[face(yaw=25, pitch=-25)]] * 12)


def test_far_face_does_not_trigger():
    assert looks([[face(w=40)]] * 20) == []


def test_unmeasurable_angle_does_not_trigger():
    assert looks([[face(yaw=None)]] * 20) == []


def test_walking_past_while_facing_away_does_not_trigger():
    assert looks([[face(yaw=80, x=i * 40)] for i in range(14)]) == []


def test_short_dropout_keeps_the_timer_but_long_one_resets_it():
    look, gone = [face()], []
    assert looks([look] * 5 + [gone] + [look] * 5)[0] == 1.6
    assert looks([look] * 5 + [gone] * 4 + [look] * 6) == []
    away = [face(yaw=70)]
    assert looks([look] * 5 + [away] * 4 + [look] * 6) == []


def test_two_people_glancing_in_turn_do_not_add_up():
    left, right = [face(x=50)], [face(x=500)]
    assert looks([left] * 5 + [right] * 5 + [left] * 5) == []


def test_slowly_moving_person_is_still_one_person():
    assert looks([[face(x=100 + 15 * i)] for i in range(12)])


def verdicts(frames, cfg=CFG, step=0.2):
    tracker, judge, out = LookTracker(), LookJudge(), []
    for i, faces in enumerate(frames):
        now = 100 + i * step
        if verdict := judge.update(tracker.update(faces, now, cfg), now, cfg):
            out.append((round(i * step, 1), verdict))
    return out


LOOK, AWAY = [face()], []


def alerts(frames, cfg=CFG):
    return [when for when, verdict in verdicts(frames, cfg) if verdict == "alert"]


def test_three_second_glance_does_not_alert():
    assert verdicts([LOOK] * 16 + [AWAY] * 200) == [(1.6, "glance")]


def test_five_seconds_alert_once():
    assert verdicts([LOOK] * 60) == [(1.6, "glance"), (5.0, "alert")]


def test_glances_in_one_visit_add_up_but_far_apart_they_do_not():
    assert len(alerts(([LOOK] * 12 + [AWAY] * 25) * 3)) == 1
    assert alerts(([LOOK] * 12 + [AWAY] * 170) * 4) == []


def test_owner_sitting_there_gets_one_alert_and_a_reminder_after_five_minutes():
    # Looks for 4 s, looks away for 3 s, and so on for 6 minutes.
    got = alerts(([LOOK] * 20 + [AWAY] * 15) * 52)
    assert len(got) == 2 and 300 <= got[1] - got[0] < 306


def test_new_visit_alerts_at_once_without_a_cooldown():
    got = alerts([LOOK] * 30 + [AWAY] * 160 + [LOOK] * 30)
    assert len(got) == 2 and abs(got[1] - 43) < 0.3


def test_short_dropouts_do_not_count_twice():
    got = alerts(([LOOK] * 8 + [AWAY]) * 6)
    assert len(got) == 1 and 4.9 <= got[0] <= 5.5


def test_two_people_together_are_not_counted_double():
    assert alerts([[face(x=50), face(x=500)]] * 30) == [5.0]


def test_stay_zero_alerts_on_the_first_look():
    assert alerts([LOOK] * 12, DetectionConfig(stay_seconds=0)) == [1.6]
