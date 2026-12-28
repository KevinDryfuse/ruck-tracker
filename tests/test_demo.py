from datetime import date
from zoneinfo import ZoneInfo

from app.demo import seed
from app.models import Ruck

EASTERN = ZoneInfo("America/New_York")


def test_demo_fills_the_year_up_to_today(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        added = seed(session, 2027, date(2027, 3, 1), EASTERN)

    rucks = all_rucks(app)
    assert added == len(rucks)
    # About four days in five, over 60 days.
    assert 35 <= added <= 60
    assert min(ruck.local_date for ruck in rucks) >= date(2027, 1, 1)
    assert max(ruck.local_date for ruck in rucks) <= date(2027, 3, 1)


def test_demo_is_the_same_each_time(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 2, 1), EASTERN)
        first = [round(ruck.miles, 2) for ruck in session.query(Ruck).order_by(Ruck.id)]
        session.query(Ruck).delete()
        session.commit()
        seed(session, 2027, date(2027, 2, 1), EASTERN)

    assert [round(ruck.miles, 2) for ruck in all_rucks(app)] == first


def test_demo_adds_nothing_before_the_year(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        added = seed(session, 2027, date(2026, 12, 28), EASTERN)

    assert added == 0
    assert all_rucks(app) == []
