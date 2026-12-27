from __future__ import annotations

import wave
from pathlib import Path
from typing import List

import numpy as np


def synthesize_tech_bgm(
    total_duration: float,
    scene_boundaries: List[float],
    out_wav: Path,
    sr: int = 44100,
    bpm: float = 112.0,
) -> Path:
    """Generate a clean, royalty-free procedural tech-ambient BGM + subtle scene
    transition whoosh/chime SFX in pure NumPy (zero external assets/copyright risk)."""
    n_samples = int(sr * (total_duration + 0.5))
    t = np.arange(n_samples, dtype=np.float32) / sr

    # 1. Warm lo-fi minor synth pad progression (Am - F - C - G)
    chords = [
        (220.00, 261.63, 329.63),  # Am
        (174.61, 220.00, 261.63),  # F
        (196.00, 261.63, 329.63),  # C/G
        (196.00, 246.94, 293.66),  # G
    ]
    bar_sec = 4.0 * (60.0 / bpm)  # 4 beats per bar
    pad = np.zeros(n_samples, dtype=np.float32)
    bar_idx = 0
    cursor = 0.0
    while cursor < total_duration:
        start_i = int(cursor * sr)
        end_i = min(n_samples, int((cursor + bar_sec) * sr))
        seg_t = np.arange(end_i - start_i, dtype=np.float32) / sr
        freqs = chords[bar_idx % len(chords)]
        # Smooth attack/release envelope per bar
        env = np.minimum(seg_t / 0.25, 1.0) * np.minimum(((bar_sec - seg_t).clip(min=0)) / 0.35, 1.0)
        chord_wave = sum(np.sin(2.0 * np.pi * f * seg_t) for f in freqs) / 3.0
        # Gentle harmonic shimmer
        chord_wave += 0.25 * np.sin(2.0 * np.pi * (freqs[0] * 2.0) * seg_t)
        pad[start_i:end_i] += 0.14 * env * chord_wave
        cursor += bar_sec
        bar_idx += 1

    # 2. Soft electronic pulse kick + crisp subtle hi-hat groove
    beat_sec = 60.0 / bpm
    perc = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(123)
    beat_num = 0
    b_time = 0.0
    while b_time < total_duration:
        s_i = int(b_time * sr)
        # Soft kick on beats 0 and 2
        if beat_num % 2 == 0:
            k_len = min(int(0.14 * sr), n_samples - s_i)
            kt = np.arange(k_len, dtype=np.float32) / sr
            freq_sweep = 95.0 * np.exp(-kt * 26.0) + 42.0
            phase = 2.0 * np.pi * np.cumsum(freq_sweep) / sr
            k_env = np.exp(-kt * 22.0)
            perc[s_i : s_i + k_len] += 0.22 * k_env * np.sin(phase)
        # Subtle pluck arpeggio on eighth notes
        arp_freqs = [440.0, 523.25, 659.25, 587.33, 440.0, 659.25, 523.25, 493.88]
        af = arp_freqs[beat_num % len(arp_freqs)]
        a_len = min(int(0.16 * sr), n_samples - s_i)
        at = np.arange(a_len, dtype=np.float32) / sr
        a_env = np.exp(-at * 18.0)
        perc[s_i : s_i + a_len] += 0.06 * a_env * np.sin(2.0 * np.pi * af * at)

        # Crisp soft shaker on off-beats
        off_i = int((b_time + beat_sec * 0.5) * sr)
        if off_i < n_samples:
            h_len = min(int(0.035 * sr), n_samples - off_i)
            ht = np.arange(h_len, dtype=np.float32) / sr
            noise = rng.standard_normal(h_len).astype(np.float32)
            # Simple high-pass via first difference
            hp = np.diff(noise, prepend=0.0)
            perc[off_i : off_i + h_len] += 0.03 * np.exp(-ht * 85.0) * hp

        b_time += beat_sec * 0.5
        beat_num += 1

    # 3. Subtle transition pop/chime at each scene boundary
    sfx = np.zeros(n_samples, dtype=np.float32)
    for idx, bnd in enumerate(scene_boundaries):
        if idx == 0:
            continue
        s_i = int(bnd * sr)
        if 0 <= s_i < n_samples:
            c_len = min(int(0.22 * sr), n_samples - s_i)
            ct = np.arange(c_len, dtype=np.float32) / sr
            # Rising pleasant UI chime
            c_env = np.exp(-ct * 16.0)
            tone = np.sin(2.0 * np.pi * 587.33 * ct) + 0.6 * np.sin(2.0 * np.pi * 880.0 * ct)
            sfx[s_i : s_i + c_len] += 0.14 * c_env * tone

    mix = pad + perc + sfx
    # Fade in & fade out cleanly
    fade_in = min(int(0.5 * sr), n_samples)
    fade_out = min(int(1.2 * sr), n_samples)
    mix[:fade_in] *= np.linspace(0.0, 1.0, fade_in, dtype=np.float32)
    mix[-fade_out:] *= np.linspace(1.0, 0.0, fade_out, dtype=np.float32)

    # Normalize safely
    peak = float(np.max(np.abs(mix))) + 1e-6
    mix = (mix / peak) * 0.65

    pcm = np.clip(mix * 32767, -32768, 32767).astype(np.int16)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav
