# STL profile with per-packet-group statistics, used by the telemetry tests (#9):
#   pg_id 7: flow stats (STLFlowStats)   pg_id 8: latency + flow stats (STLFlowLatencyStats)
# Tunables: --pps <rate per stream>
import argparse

from trex.stl.api import (
    IP,
    UDP,
    Ether,
    STLFlowLatencyStats,
    STLFlowStats,
    STLPktBuilder,
    STLStream,
    STLTXCont,
)


class UdpPgid:
    def get_streams(self, tunables, **kwargs):
        parser = argparse.ArgumentParser(description="udp_pgid")
        parser.add_argument("--pps", type=float, default=1000.0)
        args = parser.parse_args(tunables)

        def pkt(sport):
            return STLPktBuilder(
                pkt=Ether()
                / IP(src="16.0.0.1", dst="48.0.0.1")
                / UDP(sport=sport, dport=12)
                / (b"x" * 40)
            )

        return [
            STLStream(packet=pkt(1025), mode=STLTXCont(pps=args.pps), flow_stats=STLFlowStats(7)),
            STLStream(
                packet=pkt(1026),
                mode=STLTXCont(pps=args.pps),
                flow_stats=STLFlowLatencyStats(8),
            ),
        ]


def register():
    return UdpPgid()
