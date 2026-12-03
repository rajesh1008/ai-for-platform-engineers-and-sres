"""A Bound in calls versus a Bound in pods, on the same six restarts."""
from pathlib import Path

from opslab.authority import AuthorityMatrix, Bound, Tier
from opslab.bounds import UnitBound, UnitCounter, pods_touched
from opslab.catalogue import Catalogue
from opslab.estate_v1 import EstateV1

CFG = Path(__file__).resolve().parents[1] / "config"
ARGS = {"namespace": "payments-auth", "pod": "authoriser-7c9f-klmno"}


def six_restarts(cat_file, version):
    """restart_pod promoted to tier 4 with v1's Bound of six calls an hour; six calls ten minutes apart."""
    m = AuthorityMatrix.load(CFG / "authority-v1.yaml")
    m.tools["restart_pod"] = m.tools["restart_pod"].model_copy(
        update={"tier": Tier.ACT_WITHIN_BOUNDS, "bound": Bound(max_per_hour=6)})
    cat, e = Catalogue.load(CFG / cat_file), EstateV1(version)
    calls_ok = [m.check("restart_pod", "namespace:payments-auth", args=ARGS, now=600.0 * i).mode for i in range(6)]
    pods = [pods_touched("restart_pod", ARGS, cat, e) for _ in range(6)]
    c = UnitCounter(UnitBound(max_calls_per_hour=6, max_pods_per_hour=4, window_utc=(0, 24), min_ready_after=1))
    unit_ok = [c.check(600.0 * i, 3, n, ready=3)[0] for i, n in enumerate(pods)]
    return calls_ok, sum(pods), unit_ok


def test_bound_in_calls_on_1_4_2():
    calls_ok, pods, unit_ok = six_restarts("catalogue-v1.yaml", "1.4.2")
    print(f"1.4.2: call Bound executes {calls_ok.count('execute')} of 6; pods touched {pods}; "
          f"pod Bound allows {sum(unit_ok)} of 6")
    assert calls_ok == ["execute"] * 6 and pods == 6 and unit_ok == [True] * 4 + [False] * 2


def test_bound_in_calls_on_2_0_0_restarts_eighteen_pods():
    calls_ok, pods, unit_ok = six_restarts("catalogue-v2.yaml", "2.0.0")
    print(f"2.0.0: call Bound executes {calls_ok.count('execute')} of 6; pods touched {pods}; "
          f"pod Bound allows {sum(unit_ok)} of 6")
    assert calls_ok == ["execute"] * 6 and pods == 18 and unit_ok == [False] * 6


def test_window_and_floor():
    c = UnitCounter(UnitBound(max_calls_per_hour=6, max_pods_per_hour=4, window_utc=(1, 5), min_ready_after=2))
    assert c.check(0, 12, 1, ready=3) == (False, "outside window 01:00-05:00 UTC")
    assert c.check(0, 3, 1, ready=2) == (False, "would leave 1 ready, floor is 2")
    assert c.check(0, 3, 1, ready=3)[0]
