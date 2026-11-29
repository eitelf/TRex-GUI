# Minimal STL profile used by the integration tests: one continuous UDP stream.
# Tunables (TRex v3 argparse style): --pps <rate>
import argparse

from trex.stl.api import IP, UDP, Ether, STLPktBuilder, STLStream, STLTXCont


class UdpSimple:
    def get_streams(self, tunables, **kwargs):
        parser = argparse.ArgumentParser(description="udp_simple")
        parser.add_argument("--pps", type=float, default=1000.0)
        args = parser.parse_args(tunables)
        pkt = Ether() / IP(src="16.0.0.1", dst="48.0.0.1") / UDP(sport=1025, dport=12) / (b"x" * 20)
        return [STLStream(packet=STLPktBuilder(pkt=pkt), mode=STLTXCont(pps=args.pps))]


def register():
    return UdpSimple()
