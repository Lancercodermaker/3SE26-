"""Receive RoboMaster red L1 on the bench Pluto at 192.168.4.2."""

from sdr_receiver_py_wrapper.vendor import (
    receiving_messages_adaptive_filter_v67_l2cal_20260505_l2rescue_80k_g40 as receiver,
)


def main():
    receiver.TUNE_CFG["TEAM"] = "RED"
    receiver.select_tune_target("L1")
    receiver.STATE["MANUAL_RX_GAINS"]["L1"] = 0
    receiver.main()


if __name__ == "__main__":
    main()
