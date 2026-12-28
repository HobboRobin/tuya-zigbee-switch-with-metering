"""A new power level is confirmed with an acknowledged report once it settles.

The stack reports a measurement change once, unacknowledged, and treats the
value as reported as soon as the frame leaves. A reading that keeps moving is
reported again with the next change, but one that drops to a level and stays
there is not: if that single frame is lost, nothing reports it again until the
max interval (10 h). Observed on a Nous A1Z: a projector went to standby,
apparent power and current followed, and Z2M showed 37 W for 8.5 hours while
the plug measured 0 W.

Once the active power has stayed at a new level for a while, the firmware sends
the readings once more, straight to the coordinator with an APS
acknowledgement, so the stack retries them until they are delivered.
"""

import pytest

from conftest import Device

ZCL_CLUSTER_ELECTRICAL_MEASUREMENT = 0x0B04
ATTR_RMS_CURRENT = 0x0508
ATTR_ACTIVE_POWER = 0x050B
ATTR_APPARENT_POWER = 0x050F

SAMPLE_MS = 5000  # HLW8012_SAMPLE_INTERVAL_MS
CONFIRM_DELAY_MS = 10000  # ELEC_MEAS_CONFIRM_DELAY_MS



# HLW metering + relay on EP1: relay D2, CF=A1, CF1=C2, SEL=B1.
@pytest.fixture
def device_config() -> str:
    return "Stub;Stub;RD2;EPA1C2B1;M;"


CF_PIN = "A1"


def _confirmed(dev: Device, attr: int | None = None) -> list:
    return [
        e
        for e in dev._events
        if e.kind == "zcl_report"
        and e.payload.get("dst") == "coordinator"
        and int(e.payload["cluster"], 16) == ZCL_CLUSTER_ELECTRICAL_MEASUREMENT
        and (attr is None or int(e.payload["attr"], 16) == attr)
    ]


def _sample(dev: Device, cf_pulses: int) -> None:
    """Feed one 5 s sample worth of CF pulses and let the meter latch it."""
    dev.p.exec(f"set_counter {dev._parse_pin(CF_PIN)} {cf_pulses}")
    dev.step_time(SAMPLE_MS)
    dev.step_time(50)


def _hold(dev: Device, cf_pulses: int, ms: int) -> None:
    """Keep a constant load for `ms`: the meter counts pulses per sample."""
    for _ in range(ms // (SAMPLE_MS + 50)):
        _sample(dev, cf_pulses)


def _joined_idle(dev: Device) -> None:
    dev.freeze_time()
    dev.set_network(1)
    _sample(dev, 0)
    _sample(dev, 0)
    dev.step_time(CONFIRM_DELAY_MS * 2)
    dev.clear_events()


def test_settled_power_is_confirmed_to_the_coordinator(device: Device):
    _joined_idle(device)

    _sample(device, 1000)
    # Not before the reading has had time to settle ...
    _hold(device, 1000, CONFIRM_DELAY_MS // 2)
    assert _confirmed(device) == []

    # ... then power, current and apparent power, acknowledged, once.
    _hold(device, 1000, CONFIRM_DELAY_MS * 3)
    assert len(_confirmed(device, ATTR_ACTIVE_POWER)) == 1
    assert len(_confirmed(device, ATTR_RMS_CURRENT)) == 1
    assert len(_confirmed(device, ATTR_APPARENT_POWER)) == 1


def test_drop_to_standby_is_confirmed(device: Device):
    """The observed failure: a load drops to near zero and stays there."""
    _joined_idle(device)
    _hold(device, 1000, CONFIRM_DELAY_MS * 2)
    device.clear_events()

    _hold(device, 0, CONFIRM_DELAY_MS * 2)

    assert len(_confirmed(device, ATTR_ACTIVE_POWER)) == 1


def test_steady_load_sends_no_extra_reports(device: Device):
    _joined_idle(device)
    _hold(device, 1000, CONFIRM_DELAY_MS * 2)
    device.clear_events()

    # The same level for a minute: nothing new to confirm.
    _hold(device, 1000, 60000)

    assert _confirmed(device) == []


def test_ramp_is_confirmed_once_when_it_settles(device: Device):
    """A load warming up is confirmed once, with the level it ends at."""
    _joined_idle(device)

    for pulses in (200, 400, 600, 800, 1000):
        _sample(device, pulses)
    assert _confirmed(device) == []

    _hold(device, 1000, CONFIRM_DELAY_MS * 2)
    assert len(_confirmed(device, ATTR_ACTIVE_POWER)) == 1


def test_no_confirmation_while_not_joined(device: Device):
    device.freeze_time()
    device.set_network(0)
    _sample(device, 0)
    device.clear_events()

    _hold(device, 1000, CONFIRM_DELAY_MS * 2)

    assert _confirmed(device) == []
