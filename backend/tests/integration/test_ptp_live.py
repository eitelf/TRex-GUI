"""PTP time reference against a real linuxptp (#39): ptp4l master and slave on a veth pair.

CI starts them (see the ``ptp`` job) and sets TREX_GUI_PTP_SLAVE / TREX_GUI_PTP_MASTER to
their read-only management sockets. The GUI runs as a normal user: the read-only socket
needs no root.
"""

from __future__ import annotations

import os

import pytest

from trex_gui.timeref import TimeRefSettings, ptp_query

SLAVE = os.environ.get("TREX_GUI_PTP_SLAVE")
MASTER = os.environ.get("TREX_GUI_PTP_MASTER")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (SLAVE and MASTER), reason="no linuxptp (TREX_GUI_PTP_*) set"),
]


def test_the_grandmaster_host_is_a_valid_reference():
    st = ptp_query(TimeRefSettings(source="ptp", ptp_socket=MASTER))
    assert st.ok, st.message
    assert st.ptp_port_state == "MASTER"
    assert "this host is the PTP grandmaster" in (st.message or "")


def test_the_slave_follows_the_master():
    master = ptp_query(TimeRefSettings(source="ptp", ptp_socket=MASTER))
    st = ptp_query(TimeRefSettings(source="ptp", ptp_socket=SLAVE))
    assert st.ptp_grandmaster == master.ptp_grandmaster
    # software timestamping on one shared system clock: the servo may not lock (both ends
    # move the same clock), so UNCALIBRATED is fine here; a real host reaches SLAVE
    assert st.ptp_port_state in ("SLAVE", "UNCALIBRATED")
    assert st.ptp_master_offset_ns is not None
    assert st.ok == (st.ptp_port_state == "SLAVE")


def test_a_wrong_domain_gets_no_answer():
    st = ptp_query(TimeRefSettings(source="ptp", ptp_socket=SLAVE, ptp_domain=7))
    assert not st.ok and "no answer" in (st.message or "")
