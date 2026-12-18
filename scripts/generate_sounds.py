#!/usr/bin/env python3
"""
Deterministic mathematical sound synthesizer for chess-mvp.

Synthesizes 4 completely original, natural wood-on-wood chess sound effects
without any external audio samples, recordings, or slicing:
  - assets/sounds/chess/move-self.mp3  (warm wooden placement)
  - assets/sounds/chess/capture.mp3    (crisp two-piece wooden collision)
  - assets/sounds/chess/castle.mp3     (natural dual-tap king + rook placement)
  - assets/sounds/chess/move-check.mp3 (bright, distinct hardwood snap)

Physical-modeling synthesis components:
  1. Band-pass filtered short contact-noise transient (wood surface roughness).
  2. Heavily damped low-mid board/table body thump with slight pitch droop.
  3. Inharmonic, rapidly damped hardwood modal resonators (Q ~ 4-9, non-metallic).
  4. Subtle low-passed stereo early reflections for organic room presence.

Original project assets planned for release under the MIT License.
"""

import hashlib
import math
import subprocess
from pathlib import Path
from typing import List, Tuple
import numpy as np

SEED = 20261218
SR = 48000
REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "assets" / "sounds" / "chess"


def biquad_filter(x: np.ndarray, b0: float, b1: float, b2: float, a1: float, a2: float) -> np.ndarray:
    """Direct Form II Transposed biquad filter (pure numpy/Python, zero external DSP deps)."""
    y = np.empty_like(x, dtype=np.float64)
    z1 = 0.0
    z2 = 0.0
    for i in range(len(x)):
        xi = float(x[i])
        yi = b0 * xi + z1
        z1 = b1 * xi - a1 * yi + z2
        z2 = b2 * xi - a2 * yi
        y[i] = yi
    return y


def bandpass(x: np.ndarray, fc: float, q: float, sr: int = SR) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / sr
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    return biquad_filter(x, alpha / a0, 0.0, -alpha / a0, (-2.0 * math.cos(w0)) / a0, (1.0 - alpha) / a0)


def lowpass(x: np.ndarray, fc: float, q: float = 0.707, sr: int = SR) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / sr
    c = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    return biquad_filter(x, ((1.0 - c) * 0.5) / a0, (1.0 - c) / a0, ((1.0 - c) * 0.5) / a0, (-2.0 * c) / a0, (1.0 - alpha) / a0)


def highpass(x: np.ndarray, fc: float, q: float = 0.707, sr: int = SR) -> np.ndarray:
    w0 = 2.0 * math.pi * fc / sr
    c = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    a0 = 1.0 + alpha
    return biquad_filter(x, ((1.0 + c) * 0.5) / a0, -(1.0 + c) / a0, ((1.0 + c) * 0.5) / a0, (-2.0 * c) / a0, (1.0 - alpha) / a0)


def wood_tap(
    rng: np.random.Generator,
    dur_ms: float,
    body_freq: float,
    body_amp: float,
    body_tau_ms: float,
    modes: List[Tuple[float, float, float]],  # (freq_hz, amp, tau_ms)
    noise_fc: float,
    noise_q: float,
    noise_amp: float,
    noise_tau_ms: float,
    attack_ms: float = 0.45,
) -> np.ndarray:
    """Synthesizes a single organic wood-on-wood percussive impulse."""
    n = int(round(dur_ms * SR / 1000.0))
    t = np.arange(n, dtype=np.float64) / SR
    out = np.zeros(n, dtype=np.float64)

    # 1. Board / table body thump with natural 9% downward pitch droop on impact
    droop_tau = max(body_tau_ms * 0.65, 4.0) / 1000.0
    inst_freq = body_freq * (1.0 + 0.09 * np.exp(-t / droop_tau))
    phase = 2.0 * math.pi * np.cumsum(inst_freq) / SR
    out += body_amp * np.sin(phase) * np.exp(-t / (body_tau_ms / 1000.0))

    # 2. Heavily damped inharmonic hardwood modal resonances
    for freq, amp, tau_ms in modes:
        ph0 = rng.uniform(0.0, 2.0 * math.pi)
        env = np.exp(-t / (tau_ms / 1000.0))
        out += amp * np.sin(2.0 * math.pi * freq * t + ph0) * env

    # 3. Short band-pass filtered impact noise transient (wood grain contact)
    raw_noise = rng.standard_normal(n)
    bp_noise = bandpass(raw_noise, noise_fc, noise_q)
    # Normalize filtered noise energy before applying envelope
    bp_noise /= (np.std(bp_noise) + 1e-12) * 3.0
    noise_env = np.exp(-t / (noise_tau_ms / 1000.0))
    out += noise_amp * bp_noise * noise_env

    # Smooth raised-cosine attack to eliminate digital click artifacts
    att_n = max(1, int(round(attack_ms * SR / 1000.0)))
    if att_n < n:
        ramp = 0.5 * (1.0 - np.cos(math.pi * np.arange(att_n) / att_n))
        out[:att_n] *= ramp

    return out


def mix_at(buf: np.ndarray, src: np.ndarray, delay_ms: float, gain: float = 1.0) -> None:
    start = int(round(delay_ms * SR / 1000.0))
    if start >= len(buf):
        return
    end = min(len(buf), start + len(src))
    buf[start:end] += gain * src[: end - start]


def finalize_stereo(mono: np.ndarray, target_peak_db: float, room_wet: float = 0.14) -> np.ndarray:
    """Adds subtle low-passed wooden-table early reflections, removes DC, normalizes peak."""
    # Remove any DC offset and sub-sonic rumble (< 55 Hz)
    mono = highpass(mono - np.mean(mono), 55.0, 0.707)

    # Subtle asymmetric early reflections (desk / room micro-ambience)
    refl_l = np.zeros_like(mono)
    refl_r = np.zeros_like(mono)
    mix_at(refl_l, mono, 5.2, 0.55)
    mix_at(refl_l, mono, 12.8, 0.25)
    mix_at(refl_r, mono, 6.9, 0.52)
    mix_at(refl_r, mono, 15.1, 0.24)
    refl_l = lowpass(refl_l, 2200.0, 0.707)
    refl_r = lowpass(refl_r, 2000.0, 0.707)

    left = mono + room_wet * refl_l
    right = mono + room_wet * refl_r

    # Clean cosine fade-out on the last 18 ms so loop/tail ends at exact 0.0
    fade_n = min(len(left) // 4, int(round(18.0 * SR / 1000.0)))
    if fade_n > 1:
        fade = 0.5 * (1.0 + np.cos(math.pi * np.arange(fade_n) / (fade_n - 1)))
        left[-fade_n:] *= fade
        right[-fade_n:] *= fade

    # Peak normalize to target_peak_db (zero clipping guaranteed)
    peak = max(float(np.max(np.abs(left))), float(np.max(np.abs(right))), 1e-12)
    target_lin = 10.0 ** (target_peak_db / 20.0)
    scale = target_lin / peak
    stereo = np.stack([left * scale, right * scale], axis=1)
    return np.clip(stereo, -0.98, 0.98)


def encode_mp3(stereo: np.ndarray, out_path: Path) -> str:
    """Encodes float64 stereo [-1, 1] to bit-exact 48 kHz 128 kbps MP3 via ffmpeg."""
    pcm16 = np.round(stereo * 32767.0).astype("<i2").tobytes()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
        "-c:a", "libmp3lame", "-b:a", "128k",
        "-map_metadata", "-1",
        "-fflags", "+bitexact",
        "-flags:a", "+bitexact",
        "-write_xing", "0",
        str(out_path),
    ]
    subprocess.run(cmd, input=pcm16, check=True)
    return hashlib.sha256(out_path.read_bytes()).hexdigest()


def build_all() -> dict:
    results = {}

    # 1. move-self.mp3 — Soft, warm, natural wooden placement (~155 ms)
    rng1 = np.random.default_rng(SEED + 1)
    buf1 = np.zeros(int(0.155 * SR), dtype=np.float64)
    tap1 = wood_tap(
        rng1, dur_ms=85,
        body_freq=225.0, body_amp=0.26, body_tau_ms=9.5,
        modes=[
            (540.0, 0.52, 8.2),
            (840.0, 0.44, 6.4),
            (1240.0, 0.28, 4.6),
            (1720.0, 0.14, 3.2),
        ],
        noise_fc=1250.0, noise_q=1.15, noise_amp=0.52, noise_tau_ms=2.2,
        attack_ms=0.50,
    )
    mix_at(buf1, tap1, 2.0, 1.0)
    st1 = finalize_stereo(buf1, target_peak_db=-4.2, room_wet=0.11)
    results["move-self.mp3"] = encode_mp3(st1, OUT_DIR / "move-self.mp3")

    # 2. capture.mp3 — Sharper, fuller two-piece wooden collision (~260 ms)
    rng2 = np.random.default_rng(SEED + 2)
    buf2 = np.zeros(int(0.260 * SR), dtype=np.float64)
    knock = wood_tap(
        rng2, dur_ms=70,
        body_freq=290.0, body_amp=0.18, body_tau_ms=7.0,
        modes=[
            (920.0, 0.48, 6.2),
            (1510.0, 0.42, 4.8),
            (2360.0, 0.28, 3.5),
            (3420.0, 0.14, 2.4),
        ],
        noise_fc=2500.0, noise_q=0.95, noise_amp=0.78, noise_tau_ms=2.4,
        attack_ms=0.28,
    )
    land = wood_tap(
        rng2, dur_ms=105,
        body_freq=215.0, body_amp=0.32, body_tau_ms=11.0,
        modes=[
            (580.0, 0.54, 8.8),
            (920.0, 0.38, 6.5),
            (1420.0, 0.22, 4.4),
        ],
        noise_fc=1500.0, noise_q=1.05, noise_amp=0.54, noise_tau_ms=2.8,
        attack_ms=0.38,
    )
    mix_at(buf2, knock, 2.0, 0.90)
    mix_at(buf2, land, 13.0, 1.00)
    st2 = finalize_stereo(buf2, target_peak_db=-4.0, room_wet=0.13)
    results["capture.mp3"] = encode_mp3(st2, OUT_DIR / "capture.mp3")

    # 3. castle.mp3 — Two distinct natural wooden taps: king (0ms) + rook (92ms) (~280 ms)
    rng3 = np.random.default_rng(SEED + 3)
    buf3 = np.zeros(int(0.280 * SR), dtype=np.float64)
    king_tap = wood_tap(
        rng3, dur_ms=80,
        body_freq=245.0, body_amp=0.22, body_tau_ms=8.5,
        modes=[
            (590.0, 0.48, 7.2),
            (940.0, 0.38, 5.5),
            (1380.0, 0.22, 4.0),
        ],
        noise_fc=1420.0, noise_q=1.1, noise_amp=0.48, noise_tau_ms=2.0,
        attack_ms=0.45,
    )
    rook_tap = wood_tap(
        rng3, dur_ms=105,
        body_freq=210.0, body_amp=0.30, body_tau_ms=10.5,
        modes=[
            (510.0, 0.55, 8.8),
            (815.0, 0.42, 6.8),
            (1210.0, 0.25, 4.8),
            (1680.0, 0.12, 3.4),
        ],
        noise_fc=1200.0, noise_q=1.1, noise_amp=0.52, noise_tau_ms=2.4,
        attack_ms=0.48,
    )
    mix_at(buf3, king_tap, 2.0, 0.60)
    mix_at(buf3, rook_tap, 94.0, 1.00)
    st3 = finalize_stereo(buf3, target_peak_db=-3.9, room_wet=0.12)
    results["castle.mp3"] = encode_mp3(st3, OUT_DIR / "castle.mp3")

    # 4. move-check.mp3 — Bright, crisp, unmistakable hardwood snap (non-metallic!) (~260 ms)
    rng4 = np.random.default_rng(SEED + 4)
    buf4 = np.zeros(int(0.260 * SR), dtype=np.float64)
    snap_main = wood_tap(
        rng4, dur_ms=95,
        body_freq=285.0, body_amp=0.14, body_tau_ms=7.5,
        modes=[
            (1080.0, 0.48, 9.2),
            (1780.0, 0.44, 7.5),
            (2720.0, 0.32, 5.8),
            (3860.0, 0.16, 4.0),
        ],
        noise_fc=3200.0, noise_q=0.90, noise_amp=0.72, noise_tau_ms=2.6,
        attack_ms=0.25,
    )
    snap_accent = wood_tap(
        rng4, dur_ms=85,
        body_freq=340.0, body_amp=0.10, body_tau_ms=6.5,
        modes=[
            (1320.0, 0.38, 9.5),
            (2140.0, 0.32, 7.2),
            (3220.0, 0.20, 5.2),
        ],
        noise_fc=2800.0, noise_q=1.1, noise_amp=0.38, noise_tau_ms=2.2,
        attack_ms=0.32,
    )
    mix_at(buf4, snap_main, 2.0, 1.00)
    mix_at(buf4, snap_accent, 18.0, 0.48)
    st4 = finalize_stereo(buf4, target_peak_db=-4.5, room_wet=0.14)
    results["move-check.mp3"] = encode_mp3(st4, OUT_DIR / "move-check.mp3")

    return results


if __name__ == "__main__":
    hashes = build_all()
    for name, h in hashes.items():
        sz = (OUT_DIR / name).stat().st_size
        print(f"{name:16s} | {sz:5d} bytes | SHA-256={h}")
