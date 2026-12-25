import adi
import numpy as np
import time
import struct
import msvcrt
import sys

# ==========================================
# 1. PHY configuration
# ==========================================
# The transmitter uses 52 samples/bit at 1 Msps, so the real symbol rate is
# 1e6 / 52. 2.5 Msps keeps this an exact 130 samples/bit on RX.
TX_SAMPLE_RATE = 1_000_000.0
TX_SPS = 52.0
SYMBOL_RATE = TX_SAMPLE_RATE / TX_SPS
SDR_FS = int(2.5e6)
SPS = int(round(SDR_FS / SYMBOL_RATE))
RX_BUFFER_SIZE = 160_000
VERBOSE_DSP_LOGS = False

AIR_HEADER = "00000000000011110000000000001111"
POOL_MAX_BITS = 1440
POOL_KEEP_BITS = 720
POOL_STALE_KEEP_BITS = 360
CRC16_STALE_SEC = 0.75
DASH_WIDTH = 132

AC_INFO = "0010111101101111010011000111010010111001000101000100100100101110"
AC_JAM = "0001011011101000110100110111011100010101000111000111000100101101"

INFO_CMD_LENGTHS = {
    0x0A01: 24,
    0x0A02: 12,
    0x0A03: 10,
    0x0A04: 8,
    0x0A05: 36,
    0x020E: 1,
}
JAM_CMD_LENGTHS = {0x0A06: 6}

# Blue frequencies are aligned to the transmitter file.
RADAR_PARAMS = {
    "RED": {
        "INFO": {"freq": int(433.2e6), "ac": AC_INFO, "gain": 40, "rf_bw": 540_000},
        "L1": {"freq": int(432.2e6), "ac": AC_JAM, "gain": 0, "rf_bw": 1_250_000},
        "L2": {"freq": int(432.5e6), "ac": AC_JAM, "gain": 22, "rf_bw": 1_100_000},
        "L3": {"freq": int(432.8e6), "ac": AC_JAM, "gain": 25, "rf_bw": 400_000},
    },
    "BLUE": {
        "INFO": {"freq": int(433.92e6), "ac": AC_INFO, "gain": 40, "rf_bw": 540_000},
        "L1": {"freq": int(434.92e6), "ac": AC_JAM, "gain": 22, "rf_bw": 1_250_000},
        "L2": {"freq": int(434.62e6), "ac": AC_JAM, "gain": 22, "rf_bw": 1_100_000},
        "L3": {"freq": int(434.32e6), "ac": AC_JAM, "gain": 25, "rf_bw": 400_000},
    },
}

# Digital filtering is done before FM discrimination. That is important:
# once angle(rx) is taken, a much stronger adjacent signal can dominate the
# phase and the weaker INFO waveform is already damaged.
FILTER_PARAMS = {
    # INFO is asymmetric on purpose. When RED-INFO is centered, RED-L2 sits
    # around -700 kHz and its upper FSK skirt approaches -290 kHz.
    "INFO": {
        "kind": "asym_fft",
        "pass_low": -255_000.0,
        "pass_high": 315_000.0,
        "stop_low": -288_000.0,
        "stop_high": 405_000.0,
        "smooth_frac": 0.34,
        "trend_bits": 16,
        "max_ac_errors": 2,
    },
    "L1": {
        "kind": "sym_fft",
        "cutoff": 620_000.0,
        "transition": 90_000.0,
        "smooth_frac": 0.34,
        "trend_bits": 16,
        "max_ac_errors": 2,
    },
    "L2": {
        "kind": "sym_fft",
        "cutoff": 560_000.0,
        "transition": 80_000.0,
        "smooth_frac": 0.34,
        "trend_bits": 16,
        "max_ac_errors": 2,
    },
    "L3": {
        "kind": "sym_fft",
        "cutoff": 220_000.0,
        "transition": 60_000.0,
        "smooth_frac": 0.38,
        "trend_bits": 16,
        "max_ac_errors": 2,
    },
}

TUNE_CFG = {"TEAM": "RED", "TARGET": "L1"}
LAST_SDR_CFG = {"TEAM": None, "TARGET": None}

STATE = {
    "JAM_KEYS": {"L1": "---", "L2": "---", "L3": "---"},
    "JAM_KEYS_CNT": {"L1": 0, "L2": 0, "L3": 0},
    "ENCRYPT_LVL": 1,
    "STATS": {
        "AC": 0,
        "SOF": 0,
        "CRC8": 0,
        "CRC16": 0,
        "LAST_LOG": 0.0,
        "LAST_PACKET_LOG": 0.0,
        "LAST_CFG_LOG": "",
        "LAST_DATA_SNAPSHOT": None,
        "LAST_DATA_UPDATE": 0.0,
        "LAST_DATA_CHANGE": "none",
        "LAST_CRC16_TIME": 0.0,
        "LAST_CRC16_CMD": "none",
        "LOOP_MS": 0.0,
        "RX_MS": 0.0,
        "DEMOD_MS": 0.0,
        "LAST_ERROR": "",
    },
    "TRACK": {
        "TARGET": None,
        "PROFILE": None,
        "LOCK_UNTIL": 0.0,
        "LAST_CRC16": 0.0,
        "MISS": 0,
    },
    "BIT_POOLS": {},
    "POOL_SCORES": {},
}

D = {
    "POS": {"H1": (0, 0), "E2": (0, 0), "I3": (0, 0), "I4": (0, 0), "A6": (0, 0), "S7": (0, 0)},
    "HP": {"H1": 0, "E2": 0, "I3": 0, "I4": 0, "S7": 0},
    "AMMO": {"H1": 0, "I3": 0, "I4": 0, "A6": 0, "S7": 0},
    "COIN": {"Rem": 0, "Tot": 0},
    "OCCU": {
        "Sup": 0,
        "Cen": 0,
        "Trp": 0,
        "For": 0,
        "Out": 0,
        "Base": 0,
        "Tun_1": 0,
        "Tun_2": 0,
        "Tun_3": 0,
        "Tun_4": 0,
        "Hig": 0,
        "Fly": 0,
        "Roa": 0,
    },
    "BUFF": {
        "H1": {"Hp": 0, "Heat": 0, "Def": 0, "Vul": 0, "Atk": 0},
        "E2": {"Hp": 0, "Heat": 0, "Def": 0, "Vul": 0, "Atk": 0},
        "I3": {"Hp": 0, "Heat": 0, "Def": 0, "Vul": 0, "Atk": 0},
        "I4": {"Hp": 0, "Heat": 0, "Def": 0, "Vul": 0, "Atk": 0},
        "S7": {"Hp": 0, "Heat": 0, "Def": 0, "Vul": 0, "Atk": 0, "Pose": 0},
    },
    "ID": "0x0000",
    "BIT_POOL": "",
}


# ==========================================
# 2. Protocol parsing
# ==========================================
def is_printable(s):
    return all(32 <= ord(c) <= 126 for c in s)


def validate_and_parse(cmd_id, p):
    try:
        now = time.time()
        if VERBOSE_DSP_LOGS and now - STATE["STATS"]["LAST_PACKET_LOG"] > 0.5:
            STATE["STATS"]["LAST_ERROR"] = f"CRC16 PASS cmd={hex(cmd_id)} payload={p.hex()[:32]}..."
            STATE["STATS"]["LAST_PACKET_LOG"] = now

        if cmd_id == 0x0A01 and len(p) >= 24:
            v = struct.unpack("<12h", p[:24])
            if 0 <= v[0] <= 2800:
                D["POS"]["H1"], D["POS"]["E2"], D["POS"]["I3"] = (v[0], v[1]), (v[2], v[3]), (v[4], v[5])
                D["POS"]["I4"], D["POS"]["A6"], D["POS"]["S7"] = (v[6], v[7]), (v[8], v[9]), (v[10], v[11])
        elif cmd_id == 0x0A02 and len(p) >= 12:
            v = struct.unpack("<6H", p[:12])
            if all(0 <= hp <= 450 for hp in [v[0], v[1], v[2], v[3], v[5]]):
                D["HP"]["H1"], D["HP"]["E2"], D["HP"]["I3"], D["HP"]["I4"], D["HP"]["S7"] = v[0], v[1], v[2], v[3], v[5]
        elif cmd_id == 0x0A03 and len(p) >= 10:
            v = struct.unpack("<5H", p[:10])
            if v[0] <= 100 and all(ammo <= 1500 for ammo in v[1:]):
                D["AMMO"]["H1"], D["AMMO"]["I3"], D["AMMO"]["I4"], D["AMMO"]["A6"], D["AMMO"]["S7"] = v[0], v[1], v[2], v[3], v[4]
        elif cmd_id == 0x0A04 and len(p) >= 8:
            rem_coin, tot_coin = struct.unpack("<HH", p[:4])
            occu_bits = struct.unpack("<I", p[4:8])[0]
            if rem_coin <= 3000:
                D["COIN"]["Rem"], D["COIN"]["Tot"] = rem_coin, tot_coin
                D["OCCU"] = {
                    "Sup": occu_bits & 1,
                    "Cen": (occu_bits >> 1) & 3,
                    "Trp": (occu_bits >> 3) & 1,
                    "For": (occu_bits >> 4) & 3,
                    "Out": (occu_bits >> 6) & 3,
                    "Base": (occu_bits >> 8) & 1,
                    "Tun_1": (occu_bits >> 9) & 1,
                    "Tun_2": (occu_bits >> 10) & 1,
                    "Tun_3": (occu_bits >> 11) & 1,
                    "Tun_4": (occu_bits >> 12) & 1,
                    "Hig": (occu_bits >> 13) & 1,
                    "Fly": (occu_bits >> 14) & 1,
                    "Roa": (occu_bits >> 15) & 1,
                }
        elif cmd_id == 0x0A05 and len(p) >= 36:
            v = struct.unpack("<" + "BhBBh" * 5 + "B", p[:36])
            if all(0 <= x <= 500 for x in [v[0], v[4], v[5], v[9]]):
                D["BUFF"]["H1"] = {"Hp": v[0], "Heat": v[1], "Def": v[2], "Vul": v[3], "Atk": v[4]}
                D["BUFF"]["E2"] = {"Hp": v[5], "Heat": v[6], "Def": v[7], "Vul": v[8], "Atk": v[9]}
                D["BUFF"]["I3"] = {"Hp": v[10], "Heat": v[11], "Def": v[12], "Vul": v[13], "Atk": v[14]}
                D["BUFF"]["I4"] = {"Hp": v[15], "Heat": v[16], "Def": v[17], "Vul": v[18], "Atk": v[19]}
                D["BUFF"]["S7"] = {"Hp": v[20], "Heat": v[21], "Def": v[22], "Vul": v[23], "Atk": v[24], "Pose": v[25]}
        elif cmd_id == 0x020E and len(p) >= 1:
            STATE["ENCRYPT_LVL"] = (p[0] >> 3) & 0x03
        elif cmd_id == 0x0A06 and len(p) >= 6:
            key = p[0:6].decode("ascii", errors="ignore")
            if len(key) == 6 and is_printable(key):
                target = TUNE_CFG["TARGET"]
                if target in ["L1", "L2", "L3"]:
                    STATE["JAM_KEYS_CNT"][target] += 1
                    STATE["JAM_KEYS"][target] = key
        D["ID"] = hex(cmd_id)
    except Exception as exc:
        STATE["STATS"]["LAST_ERROR"] = f"PARSE ERROR: {exc}"


def get_crc8(data):
    crc = 0xFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8C if (crc & 1) else crc >> 1
    return crc & 0xFF


def get_crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if (crc & 1) else crc >> 1
    return crc & 0xFFFF


def bits_to_bytes(bit_string):
    return bytearray(int(bit_string[i:i + 8], 2) for i in range(0, len(bit_string), 8))


def expected_lengths_for_target(target=None):
    target = target or TUNE_CFG["TARGET"]
    return INFO_CMD_LENGTHS if target == "INFO" else JAM_CMD_LENGTHS


def trim_bit_pools(max_bits=POOL_STALE_KEEP_BITS):
    for key, pool in list(STATE["BIT_POOLS"].items()):
        if len(pool) > max_bits:
            STATE["BIT_POOLS"][key] = pool[-max_bits:]


def process_pool(pool_key):
    start_sof = STATE["STATS"]["SOF"]
    start_crc8 = STATE["STATS"]["CRC8"]
    start_crc16 = STATE["STATS"]["CRC16"]
    sof = "10100101"
    bit_pool = STATE["BIT_POOLS"].get(pool_key, "")
    expected_lengths = expected_lengths_for_target(pool_key[0] if pool_key else None)
    steps = 0

    if len(bit_pool) > POOL_MAX_BITS:
        bit_pool = bit_pool[-POOL_KEEP_BITS:]

    while len(bit_pool) >= 72 and steps < 48:
        steps += 1
        idx = bit_pool.find(sof)
        if idx == -1:
            if len(bit_pool) > POOL_KEEP_BITS:
                bit_pool = bit_pool[-POOL_STALE_KEEP_BITS:]
            break

        STATE["STATS"]["SOF"] += 1

        try:
            h_bits = bit_pool[idx:idx + 40]
            if len(h_bits) < 40:
                break
            h_bytes = bits_to_bytes(h_bits)

            if get_crc8(h_bytes[:4]) != h_bytes[4]:
                bit_pool = bit_pool[idx + 1:]
                continue

            STATE["STATS"]["CRC8"] += 1
            d_len = struct.unpack("<H", h_bytes[1:3])[0]
            if d_len not in set(expected_lengths.values()):
                bit_pool = bit_pool[idx + 8:]
                continue

            total_bits = (d_len + 9) * 8
            if len(bit_pool) < idx + total_bits:
                if idx > 0:
                    bit_pool = bit_pool[idx:]
                break

            f_bits = bit_pool[idx:idx + total_bits]
            f_bytes = bits_to_bytes(f_bits)
            cmd_id = struct.unpack("<H", f_bytes[5:7])[0]
            if expected_lengths.get(cmd_id) != d_len:
                bit_pool = bit_pool[idx + 8:]
                continue

            got_crc = struct.unpack("<H", f_bytes[-2:])[0]
            calc_crc = get_crc16(f_bytes[:-2])

            if calc_crc == got_crc:
                STATE["STATS"]["CRC16"] += 1
                STATE["STATS"]["LAST_CRC16_TIME"] = time.time()
                STATE["STATS"]["LAST_CRC16_CMD"] = hex(cmd_id)
                validate_and_parse(cmd_id, f_bytes[7:-2])
                bit_pool = bit_pool[idx + total_bits:]
            else:
                now = time.time()
                if VERBOSE_DSP_LOGS and now - STATE["STATS"]["LAST_LOG"] > 0.5:
                    STATE["STATS"]["LAST_ERROR"] = (
                        f"CRC16 FAIL len={d_len} head={f_bytes[:8].hex()} got={got_crc:04x} calc={calc_crc:04x}"
                    )
                    STATE["STATS"]["LAST_LOG"] = now
                bit_pool = bit_pool[idx + 8:]
        except Exception as exc:
            STATE["STATS"]["LAST_ERROR"] = f"POOL ERROR: {exc}"
            bit_pool = bit_pool[idx + 1:]

    if len(bit_pool) > POOL_MAX_BITS:
        bit_pool = bit_pool[-POOL_KEEP_BITS:]
    STATE["BIT_POOLS"][pool_key] = bit_pool

    return {
        "SOF": STATE["STATS"]["SOF"] - start_sof,
        "CRC8": STATE["STATS"]["CRC8"] - start_crc8,
        "CRC16": STATE["STATS"]["CRC16"] - start_crc16,
    }


# ==========================================
# 3. DSP helpers
# ==========================================
def make_fft_mask(n, cfg):
    freqs = np.fft.fftfreq(n, d=1.0 / SDR_FS)
    mask = np.zeros(n, dtype=np.float32)

    if cfg["kind"] == "sym_fft":
        cutoff = cfg["cutoff"]
        transition = cfg["transition"]
        abs_f = np.abs(freqs)
        mask[abs_f <= cutoff] = 1.0
        edge = (abs_f > cutoff) & (abs_f < cutoff + transition)
        mask[edge] = 0.5 * (1.0 + np.cos(np.pi * (abs_f[edge] - cutoff) / transition))
        return mask

    pass_low = cfg["pass_low"]
    pass_high = cfg["pass_high"]
    stop_low = cfg["stop_low"]
    stop_high = cfg["stop_high"]

    mask[(freqs >= pass_low) & (freqs <= pass_high)] = 1.0

    left = (freqs > stop_low) & (freqs < pass_low)
    mask[left] = 0.5 * (1.0 - np.cos(np.pi * (freqs[left] - stop_low) / (pass_low - stop_low)))

    right = (freqs > pass_high) & (freqs < stop_high)
    mask[right] = 0.5 * (1.0 + np.cos(np.pi * (freqs[right] - pass_high) / (stop_high - pass_high)))

    return mask


FFT_MASK_CACHE = {}


def filter_iq(rx_data, cfg):
    key = (len(rx_data), tuple(sorted((k, float(v) if isinstance(v, (int, float)) else v) for k, v in cfg.items())))
    mask = FFT_MASK_CACHE.get(key)
    if mask is None:
        mask = make_fft_mask(len(rx_data), cfg)
        FFT_MASK_CACHE[key] = mask
    return np.fft.ifft(np.fft.fft(rx_data) * mask)


def moving_average(x, n):
    n = max(3, int(n))
    return np.convolve(x, np.ones(n, dtype=np.float64) / float(n), mode="same")


def hamming_distance(a, b):
    return sum(c1 != c2 for c1, c2 in zip(a, b))


def find_access_candidates(bits, ac_target, max_errors, max_candidates=16, exact_only=False):
    candidates = []

    exact = bits.find(ac_target)
    while exact != -1 and len(candidates) < max_candidates:
        candidates.append((exact, 0))
        exact = bits.find(ac_target, exact + 1)

    if candidates or exact_only or max_errors <= 0:
        return candidates

    ac_len = len(ac_target)
    limit = len(bits) - ac_len
    for i in range(max(0, limit + 1)):
        dist = hamming_distance(bits[i:i + ac_len], ac_target)
        if dist <= max_errors:
            candidates.append((i, dist))
            if len(candidates) >= max_candidates:
                break
    return candidates


THRESHOLD_K_VALUES = (-0.35, -0.2, -0.1, 0.0, 0.1, 0.2, 0.35)


def threshold_grid(smoothed):
    mid = float(np.median(smoothed))
    spread = float(np.percentile(smoothed, 75) - np.percentile(smoothed, 25))
    if spread < 1e-9:
        return [(0.0, mid)]
    return [(k, mid + k * spread) for k in THRESHOLD_K_VALUES]


def make_pool_key(target, polarity, shift, k):
    return (target, polarity, int(shift), round(float(k), 2))


def plan_score(plan):
    k, _threshold, shift, polarity = plan
    return STATE["POOL_SCORES"].get(make_pool_key(TUNE_CFG["TARGET"], polarity, shift, k), 0.0)


def prioritized_plans(plans):
    return sorted(plans, key=plan_score, reverse=True)


def fast_demod(rx_data, ac_target):
    target = TUNE_CFG["TARGET"]
    cfg = FILTER_PARAMS[target]

    rx_data = rx_data - np.mean(rx_data)
    filtered = filter_iq(rx_data, cfg)

    # Complex phase difference is more stable than unwrap(diff(angle())).
    raw_freq = np.angle(filtered[1:] * np.conj(filtered[:-1]))
    freq = raw_freq - np.median(raw_freq)

    trend_len = int(SPS * cfg.get("trend_bits", 16))
    if len(freq) > trend_len * 2:
        freq = freq - moving_average(freq, trend_len)

    smooth_len = max(5, int(SPS * cfg.get("smooth_frac", 0.34)))
    smoothed = moving_average(freq, smooth_len)

    found = False
    best_diag = None
    best_profile = None
    seen_candidates = set()
    touched_pools = set()
    pool_profiles = {}
    shift_step = max(1, SPS // 16)

    threshold_items = threshold_grid(smoothed)
    broad_polarities = ["+", "-"] if target == "INFO" else ["+"]
    broad_plans = [
        (k, threshold, shift, polarity)
        for k, threshold in threshold_items
        for shift in range(0, SPS, shift_step)
        for polarity in broad_polarities
    ]
    broad_plans = prioritized_plans(broad_plans)

    now = time.time()
    track = STATE["TRACK"]
    tracking = track["TARGET"] == target and track["PROFILE"] is not None and now < track["LOCK_UNTIL"]

    if tracking:
        profile = track["PROFILE"]
        tracked_thresholds = sorted(threshold_items, key=lambda item: abs(item[0] - profile["k"]))[:3]
        tracked_shifts = sorted({
            profile["shift"] % SPS,
            (profile["shift"] - shift_step) % SPS,
            (profile["shift"] + shift_step) % SPS,
        })
        tracked_plans = [
            (k, threshold, shift, profile["polarity"])
            for k, threshold in tracked_thresholds
            for shift in tracked_shifts
        ]
    else:
        tracked_plans = []

    def scan_plans(plans, exact_only, max_errors, max_candidates):
        nonlocal found, best_diag, best_profile
        hits = 0
        for k, threshold, shift, polarity in plans:
            samples = smoothed[shift::SPS]
            if polarity == "+":
                bits = "".join("1" if s > threshold else "0" for s in samples)
            else:
                bits = "".join("0" if s > threshold else "1" for s in samples)

            candidates = find_access_candidates(
                bits,
                ac_target,
                max_errors,
                max_candidates=max_candidates,
                exact_only=exact_only,
            )

            for idx, ac_errors in candidates:
                air_header = bits[idx + 64:idx + 96]
                if len(air_header) != 32 or hamming_distance(air_header, AIR_HEADER) > 1:
                    continue

                payload = bits[idx + 96:idx + 216]
                if len(payload) != 120:
                    continue

                pool_key = make_pool_key(target, polarity, shift, k)
                dedupe_key = (pool_key, idx, payload)
                if dedupe_key in seen_candidates:
                    continue
                seen_candidates.add(dedupe_key)

                STATE["STATS"]["AC"] += 1
                found = True
                hits += 1
                new_pool = STATE["BIT_POOLS"].get(pool_key, "") + payload
                if len(new_pool) > POOL_MAX_BITS:
                    new_pool = new_pool[-POOL_KEEP_BITS:]
                STATE["BIT_POOLS"][pool_key] = new_pool
                touched_pools.add(pool_key)

                raw_head = int(payload[:32], 2)
                best_profile = {"k": k, "shift": shift, "polarity": polarity}
                pool_profiles[pool_key] = best_profile
                best_diag = (
                    f"target={target} pol={polarity} ac_err={ac_errors} "
                    f"shift={shift} k={k:.2f} head=0x{raw_head:08x}"
                )
        return hits

    exact_hits = 0
    if tracked_plans:
        exact_hits += scan_plans(tracked_plans, exact_only=True, max_errors=0, max_candidates=8)

    if exact_hits == 0:
        exact_hits += scan_plans(broad_plans, exact_only=True, max_errors=0, max_candidates=8)

    rescue_hits = 0
    if not tracking and (exact_hits == 0 or target == "INFO"):
        # INFO+L2 often has a clean enough Access Code but a fragile payload
        # tail. Keep a very small fuzzy pass as a rescue path; do not let it
        # dominate the pool like the old broad search did.
        rescue_hits += scan_plans(
            broad_plans,
            exact_only=False,
            max_errors=1 if target == "INFO" else cfg.get("max_ac_errors", 0),
            max_candidates=1 if target == "INFO" else 2,
        )

    if exact_hits == 0 and rescue_hits == 0 and not tracking:
        scan_plans(
            broad_plans,
            exact_only=False,
            max_errors=cfg.get("max_ac_errors", 0),
            max_candidates=2,
        )

    if found:
        pool_delta = {"SOF": 0, "CRC8": 0, "CRC16": 0}
        crc16_profile = None
        for pool_key in touched_pools:
            delta = process_pool(pool_key)
            score = STATE["POOL_SCORES"].get(pool_key, 0.0) * 0.94
            score += delta["CRC8"] * 0.5
            score += delta["CRC16"] * 12.0
            if delta["SOF"] > 0 and delta["CRC8"] == 0:
                score -= min(delta["SOF"], 10) * 0.05
            STATE["POOL_SCORES"][pool_key] = max(0.0, min(score, 200.0))
            for name in pool_delta:
                pool_delta[name] += delta[name]
            if delta["CRC16"] > 0:
                crc16_profile = pool_profiles.get(pool_key)

        now = time.time()
        lock_bonus = 0.25
        if pool_delta["CRC8"] > 0:
            lock_bonus = 0.30
        if pool_delta["CRC16"] > 0:
            lock_bonus = 1.0

        track["TARGET"] = target
        track["LOCK_UNTIL"] = max(track["LOCK_UNTIL"], now + lock_bonus)
        if crc16_profile is not None:
            track["PROFILE"] = crc16_profile
            track["LAST_CRC16"] = now
            track["MISS"] = 0
            STATE["STATS"]["LAST_ERROR"] = ""
        else:
            track["MISS"] = track.get("MISS", 0) + 1
            last_crc16 = track.get("LAST_CRC16", 0.0)
            stale_crc16 = last_crc16 > 0.0 and (now - last_crc16) > CRC16_STALE_SEC
            if track["MISS"] >= 3 or stale_crc16:
                track["PROFILE"] = None
                track["LOCK_UNTIL"] = min(track["LOCK_UNTIL"], now + 0.15)
                trim_bit_pools()
                for key in list(STATE["POOL_SCORES"]):
                    STATE["POOL_SCORES"][key] *= 0.70

        if VERBOSE_DSP_LOGS and best_diag and now - STATE["STATS"]["LAST_LOG"] > 0.2:
            STATE["STATS"]["LAST_ERROR"] = f"AC HIT {best_diag}"
            STATE["STATS"]["LAST_LOG"] = now
    else:
        now = time.time()
        last_crc16 = track.get("LAST_CRC16", 0.0)
        if last_crc16 > 0.0 and (now - last_crc16) > CRC16_STALE_SEC:
            track["PROFILE"] = None
            track["LOCK_UNTIL"] = min(track["LOCK_UNTIL"], now + 0.15)
            trim_bit_pools()

    display_locked = time.time() < STATE["TRACK"]["LOCK_UNTIL"]
    return display_locked


# ==========================================
# 4. UI and SDR loop
# ==========================================
def apply_sdr_config(sdr):
    target = TUNE_CFG["TARGET"]
    team = TUNE_CFG["TEAM"]
    p = RADAR_PARAMS[team][target]

    if LAST_SDR_CFG["TEAM"] == team and LAST_SDR_CFG["TARGET"] == target:
        return p

    D["BIT_POOL"] = ""
    STATE["BIT_POOLS"].clear()
    STATE["POOL_SCORES"].clear()
    STATE["TRACK"]["TARGET"] = None
    STATE["TRACK"]["PROFILE"] = None
    STATE["TRACK"]["LOCK_UNTIL"] = 0.0
    STATE["TRACK"]["LAST_CRC16"] = 0.0
    STATE["TRACK"]["MISS"] = 0
    for key in ("AC", "SOF", "CRC8", "CRC16"):
        STATE["STATS"][key] = 0
    STATE["STATS"]["LAST_DATA_SNAPSHOT"] = None
    STATE["STATS"]["LAST_DATA_UPDATE"] = 0.0
    STATE["STATS"]["LAST_DATA_CHANGE"] = "none"
    STATE["STATS"]["LAST_CRC16_TIME"] = 0.0
    STATE["STATS"]["LAST_CRC16_CMD"] = "none"
    STATE["STATS"]["LAST_ERROR"] = ""

    sdr.rx_lo = int(p["freq"])
    sdr.rx_hardwaregain_chan0 = int(p["gain"])
    sdr.rx_rf_bandwidth = int(p["rf_bw"])

    LAST_SDR_CFG["TEAM"] = team
    LAST_SDR_CFG["TARGET"] = target

    cfg = FILTER_PARAMS[target]
    if cfg["kind"] == "sym_fft":
        filt = f"sym cutoff={cfg['cutoff'] / 1e3:.0f}kHz"
    else:
        filt = f"asym pass={cfg['pass_low'] / 1e3:.0f}..{cfg['pass_high'] / 1e3:.0f}kHz"
    msg = (
        f"[CFG] {team}-{target} lo={p['freq'] / 1e6:.3f}MHz "
        f"gain={p['gain']} rf_bw={p['rf_bw'] / 1e3:.0f}kHz {filt} SPS={SPS}"
    )
    STATE["STATS"]["LAST_CFG_LOG"] = msg
    return p


def handle_keyboard():
    global TUNE_CFG

    if not msvcrt.kbhit():
        return True

    try:
        key = msvcrt.getch().decode("utf-8", errors="ignore").lower()
    except Exception:
        return True

    if key == "q":
        return False
    if key == "r":
        TUNE_CFG.update({"TEAM": "RED"})
    elif key == "b":
        TUNE_CFG.update({"TEAM": "BLUE"})
    elif key == "1":
        TUNE_CFG.update({"TARGET": "INFO"})
    elif key == "2":
        TUNE_CFG.update({"TARGET": "L1"})
    elif key == "3":
        TUNE_CFG.update({"TARGET": "L2"})
    elif key == "4":
        TUNE_CFG.update({"TARGET": "L3"})

    return True


def make_data_snapshot():
    snapshot = {}

    for robot in ["H1", "E2", "I3", "I4", "S7"]:
        snapshot[f"HP.{robot}"] = D["HP"][robot]
    for robot in ["H1", "I3", "I4", "A6", "S7"]:
        snapshot[f"AMMO.{robot}"] = D["AMMO"][robot]

    snapshot["COIN.Rem"] = D["COIN"]["Rem"]
    snapshot["COIN.Tot"] = D["COIN"]["Tot"]

    for robot in ["H1", "E2", "I3", "I4", "A6", "S7"]:
        snapshot[f"POS.{robot}"] = D["POS"][robot]

    for name in ["Sup", "Cen", "Trp", "For", "Out", "Base", "Tun_1", "Tun_2", "Tun_3", "Tun_4", "Hig", "Fly", "Roa"]:
        snapshot[f"OCCU.{name}"] = D["OCCU"][name]

    for robot in ["H1", "E2", "I3", "I4", "S7"]:
        for field, value in D["BUFF"][robot].items():
            snapshot[f"BUFF.{robot}.{field}"] = value

    for lvl in ["L1", "L2", "L3"]:
        snapshot[f"KEY.{lvl}"] = STATE["JAM_KEYS"][lvl]
        snapshot[f"KEY_HITS.{lvl}"] = STATE["JAM_KEYS_CNT"][lvl]

    return snapshot


def update_data_change_state():
    snapshot = make_data_snapshot()
    last_snapshot = STATE["STATS"]["LAST_DATA_SNAPSHOT"]

    if last_snapshot is None:
        STATE["STATS"]["LAST_DATA_SNAPSHOT"] = snapshot
        return

    changes = []
    for key in sorted(snapshot):
        old_value = last_snapshot.get(key)
        new_value = snapshot[key]
        if old_value != new_value:
            changes.append((key, old_value, new_value))

    if not changes:
        return

    parts = [f"{key}:{old_value}->{new_value}" for key, old_value, new_value in changes[:4]]
    if len(changes) > 4:
        parts.append(f"+{len(changes) - 4} more")
    STATE["STATS"]["LAST_DATA_UPDATE"] = time.time()
    STATE["STATS"]["LAST_DATA_CHANGE"] = " | ".join(parts)
    STATE["STATS"]["LAST_DATA_SNAPSHOT"] = snapshot


def enable_ansi_console():
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def fit_line(text):
    return str(text)[:DASH_WIDTH].ljust(DASH_WIDTH)


def age_text(timestamp, now=None):
    if not timestamp:
        return "never"
    now = now or time.time()
    age = max(0.0, now - timestamp)
    if age < 10.0:
        return f"{age:.2f}s ago"
    return f"{age:.1f}s ago"


def profile_text():
    profile = STATE["TRACK"].get("PROFILE")
    if not profile:
        return "none"
    return f"pol={profile['polarity']} shift={profile['shift']} k={profile['k']:.2f}"


def pool_text():
    pools = STATE["BIT_POOLS"]
    if not pools:
        return "pools=0 bits=0 max=0"
    bit_counts = [len(pool) for pool in pools.values()]
    return f"pools={len(bit_counts)} bits={sum(bit_counts)} max={max(bit_counts)}"


def init_dashboard():
    enable_ansi_console()
    sys.stdout.write("\033[2J\033[H\033[?25l")
    sys.stdout.flush()


def restore_terminal():
    sys.stdout.write("\033[?25h\n")
    sys.stdout.flush()


def render_dashboard(locked, adc_peak):
    stats = STATE["STATS"]
    now = time.time()
    adc_str = "SATURATED" if adc_peak > 0.95 else f"{adc_peak:.2f}"
    status = "LOCKED" if locked else "SEARCHING"
    cfg_log = stats["LAST_CFG_LOG"] or "not configured"

    lines = [
        "V66 Adaptive SDR Receiver | R/B team | 1 INFO 2 L1 3 L2 4 L3 | Q quit",
        "=" * 82,
        f"Time: {time.strftime('%H:%M:%S')} | Tuning: {TUNE_CFG['TEAM']}-{TUNE_CFG['TARGET']} | Status: {status} | ADC Peak: {adc_str}",
        cfg_log,
        f"PHY: fs={SDR_FS} rx_buf={RX_BUFFER_SIZE} SPS={SPS} symbol_rate={SYMBOL_RATE:.3f}",
        f"Counters: AC:{stats['AC']} SOF:{stats['SOF']} CRC8:{stats['CRC8']} CRC16:{stats['CRC16']} last_cmd:{D['ID']}",
        f"Timing: data_update={age_text(stats['LAST_DATA_UPDATE'], now)} | crc16={age_text(stats['LAST_CRC16_TIME'], now)} ({stats['LAST_CRC16_CMD']}) | loop={stats['LOOP_MS']:.1f}ms rx={stats['RX_MS']:.1f}ms demod={stats['DEMOD_MS']:.1f}ms",
        f"Track: {profile_text()} | lock_until={max(0.0, STATE['TRACK']['LOCK_UNTIL'] - now):.2f}s | {pool_text()}",
        f"Last data change: {stats['LAST_DATA_CHANGE']}",
        f"Last error: {stats['LAST_ERROR'] or 'none'}",
        "-" * 82,
        f"HP:   H1:{D['HP']['H1']:<4} E2:{D['HP']['E2']:<4} I3:{D['HP']['I3']:<4} I4:{D['HP']['I4']:<4} S7:{D['HP']['S7']:<4}",
        f"AMMO: H1:{D['AMMO']['H1']:<4} I3:{D['AMMO']['I3']:<4} I4:{D['AMMO']['I4']:<4} A6:{D['AMMO']['A6']:<4} S7:{D['AMMO']['S7']:<4}",
        f"COIN: {D['COIN']['Rem']} / {D['COIN']['Tot']}",
        f"POS:  H1:{D['POS']['H1']} E2:{D['POS']['E2']} I3:{D['POS']['I3']}",
        f"      I4:{D['POS']['I4']} A6:{D['POS']['A6']} S7:{D['POS']['S7']}",
        f"OCCU: Sup:{D['OCCU']['Sup']} Cen:{D['OCCU']['Cen']} Trp:{D['OCCU']['Trp']} For:{D['OCCU']['For']} Out:{D['OCCU']['Out']} Base:{D['OCCU']['Base']}",
        f"      Tun:{D['OCCU']['Tun_1']}{D['OCCU']['Tun_2']}{D['OCCU']['Tun_3']}{D['OCCU']['Tun_4']} Hig:{D['OCCU']['Hig']} Fly:{D['OCCU']['Fly']} Roa:{D['OCCU']['Roa']}",
        "-" * 82,
    ]

    for robot in ["H1", "E2", "I3", "I4", "S7"]:
        buff = D["BUFF"][robot]
        pose = f" Pose:{buff['Pose']}" if robot == "S7" else ""
        lines.append(
            f"BUFF {robot}: Hp:{buff['Hp']} Heat:{buff['Heat']} Def:{buff['Def']} Vul:{buff['Vul']} Atk:{buff['Atk']}{pose}"
        )

    lines.extend([
        "-" * 82,
        f"JAM KEYS: L1:[ {STATE['JAM_KEYS']['L1']} ] Hits:{STATE['JAM_KEYS_CNT']['L1']} | "
        f"L2:[ {STATE['JAM_KEYS']['L2']} ] Hits:{STATE['JAM_KEYS_CNT']['L2']} | "
        f"L3:[ {STATE['JAM_KEYS']['L3']} ] Hits:{STATE['JAM_KEYS_CNT']['L3']}",
        "",
    ])

    sys.stdout.write("\033[H" + "\n".join(fit_line(line) for line in lines))
    sys.stdout.flush()


def main():
    init_dashboard()
    locked = False
    adc_peak = 0.0
    last_dashboard = 0.0

    try:
        sdr = adi.Pluto("ip:192.168.4.2")
        sdr.sample_rate = SDR_FS
        sdr.rx_buffer_size = RX_BUFFER_SIZE
        sdr.gain_control_mode_chan0 = "manual"
        try:
            sdr.filter = ""
        except Exception:
            pass

        while True:
            loop_start = time.perf_counter()
            if not handle_keyboard():
                break

            p = apply_sdr_config(sdr)
            rx_start = time.perf_counter()
            raw_rx = sdr.rx()
            STATE["STATS"]["RX_MS"] = (time.perf_counter() - rx_start) * 1000.0

            adc_peak = np.max(np.abs(raw_rx)) / 2048.0
            demod_start = time.perf_counter()
            locked = fast_demod(raw_rx, p["ac"])
            STATE["STATS"]["DEMOD_MS"] = (time.perf_counter() - demod_start) * 1000.0

            update_data_change_state()
            STATE["STATS"]["LOOP_MS"] = (time.perf_counter() - loop_start) * 1000.0

            now = time.time()
            if now - last_dashboard > 0.10:
                render_dashboard(locked, adc_peak)
                last_dashboard = now
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        STATE["STATS"]["LAST_ERROR"] = f"FATAL: {exc}"
        render_dashboard(locked, adc_peak)
        time.sleep(1.5)
    finally:
        restore_terminal()


if __name__ == "__main__":
    main()
