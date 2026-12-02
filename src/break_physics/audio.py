"""Procedural retro-rage SFX and looping dark-synthwave music synthesized in NumPy."""

from __future__ import annotations

import numpy as np
import pygame


def _pseudo_noise(n: int, seed: int = 42) -> np.ndarray:
    """Deterministic LCG noise without importing numpy.random."""
    idx = np.arange(n, dtype=np.uint32) + np.uint32(seed)
    x = idx * np.uint32(1664525) + np.uint32(1013904223)
    x ^= x >> np.uint32(13)
    x = x * np.uint32(1274126177)
    x ^= x >> np.uint32(16)
    return (x.astype(np.float64) / 2147483647.5) - 1.0


class SoundBank:
    """Generates procedural SFX and a seamless looping dark-synth music bed."""

    def __init__(
        self,
        sample_rate: int = 44100,
        muted: bool = False,
        music_volume: float = 0.75,
        sfx_volume: float = 1.0,
    ) -> None:
        self.sample_rate = sample_rate
        self.enabled = False
        self.muted = muted
        self.music_volume = max(0.0, min(1.0, music_volume))
        self.sfx_volume = max(0.0, min(1.0, sfx_volume))
        self._sounds: dict[str, pygame.mixer.Sound] = {}
        self._music_sound: pygame.mixer.Sound | None = None
        self._music_channel: pygame.mixer.Channel | None = None
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=sample_rate, size=-16, channels=2, buffer=512)
            pygame.mixer.set_num_channels(16)
            pygame.mixer.set_reserved(1)  # Protect Channel 0 exclusively for background music
            self.enabled = True
            self._build_sfx()
            self._build_music()
        except pygame.error:
            self.enabled = False

    def _to_sound(self, mono: np.ndarray, volume: float = 0.35) -> pygame.mixer.Sound:
        clipped = np.clip(mono * volume, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype(np.int16)
        stereo = np.column_stack((pcm16, pcm16))
        return pygame.sndarray.make_sound(np.ascontiguousarray(stereo))

    def _reg_sfx(self, name: str, mono: np.ndarray, base_vol: float) -> None:
        self._sounds[name] = self._to_sound(mono, volume=base_vol)

    def _build_sfx(self) -> None:
        sr = self.sample_rate

        t = np.linspace(0.0, 0.11, int(sr * 0.11), endpoint=False)
        freq = 240.0 + 520.0 * (t / 0.11) ** 0.7
        phase = 2.0 * np.pi * np.cumsum(freq) / sr
        self._reg_sfx("jump", np.sign(np.sin(phase)) * 0.5 * np.exp(-14.0 * t), 0.24)

        t = np.linspace(0.0, 0.16, int(sr * 0.16), endpoint=False)
        noise = _pseudo_noise(len(t), 42)
        freq = 320.0 * np.exp(-12.0 * t) + 70.0
        sub = np.sin(2.0 * np.pi * np.cumsum(freq) / sr)
        self._reg_sfx("dash", (0.45 * noise + 0.55 * sub) * np.exp(-16.0 * t), 0.34)

        t = np.linspace(0.0, 0.32, int(sr * 0.32), endpoint=False)
        freq = 160.0 * np.exp(-8.0 * t) + 38.0
        sub = np.sin(2.0 * np.pi * np.cumsum(freq) / sr)
        crunch = np.round((0.6 * sub + 0.4 * _pseudo_noise(len(t), 99)) * 6.0) / 6.0
        self._reg_sfx("death", crunch * np.exp(-8.5 * t), 0.42)

        t = np.linspace(0.0, 0.22, int(sr * 0.22), endpoint=False)
        burst = _pseudo_noise(len(t), 77) * (np.sin(2.0 * np.pi * 1900.0 * t) * 0.5 + 0.5)
        self._reg_sfx("shatter", burst * np.exp(-18.0 * t), 0.34)

        t = np.linspace(0.0, 0.28, int(sr * 0.28), endpoint=False)
        mod = np.sin(2.0 * np.pi * 32.0 * t) * 90.0
        freq = 220.0 + 380.0 * (t / 0.28) + mod
        wave = np.sin(2.0 * np.pi * np.cumsum(freq) / sr)
        self._reg_sfx("warp", wave * np.sin(np.pi * (t / 0.28)), 0.28)

        t = np.linspace(0.0, 0.24, int(sr * 0.24), endpoint=False)
        freq = 110.0 * np.exp(-10.0 * t) + 32.0
        slam = np.tanh(2.5 * np.sin(2.0 * np.pi * np.cumsum(freq) / sr)) * np.exp(-9.0 * t)
        self._reg_sfx("slam", slam, 0.44)

        t = np.linspace(0.0, 0.18, int(sr * 0.18), endpoint=False)
        freq = 640.0 * np.exp(-9.0 * t) + 120.0
        hit = np.tanh(3.0 * np.sin(2.0 * np.pi * np.cumsum(freq) / sr)) * np.exp(-12.0 * t)
        self._reg_sfx("hit", hit, 0.38)

        parts = []
        for n_freq in (523.25, 659.25, 783.99, 1046.50):
            nt = np.linspace(0.0, 0.14, int(sr * 0.14), endpoint=False)
            parts.append(np.sin(2.0 * np.pi * n_freq * nt) * np.exp(-7.0 * nt))
        self._reg_sfx("win", np.concatenate(parts), 0.28)

    def _build_music(self) -> None:
        """Synthesizes a seamless 8-second (16-beat @ 120 BPM) dark-synthwave loop."""
        sr = self.sample_rate
        beat_dur = 0.5
        step_dur = beat_dur / 4.0
        num_steps = 64
        total_samples = int(sr * step_dur * num_steps)
        mix = np.zeros(total_samples, dtype=np.float64)

        roots = [73.42, 73.42, 58.27, 58.27, 49.00, 49.00, 55.00, 55.00]
        arp_ratios = [2.0, 3.0, 4.0, 3.0, 4.76, 4.0, 3.0, 2.0]

        step_samples = int(sr * step_dur)
        t_step = np.linspace(0.0, step_dur, step_samples, endpoint=False)

        for s in range(num_steps):
            start = s * step_samples
            end = min(total_samples, start + step_samples)
            cur_t = t_step[: end - start]
            bar = s // 8
            root = roots[bar % len(roots)]

            bass_env = np.exp(-8.5 * cur_t)
            saw = 2.0 * ((cur_t * root) % 1.0) - 1.0
            sub = np.sin(2.0 * np.pi * root * cur_t)
            bass = (0.45 * np.tanh(1.6 * saw) + 0.55 * sub) * bass_env * 0.42

            kick = np.zeros_like(cur_t)
            if s % 4 == 0:
                kf = 125.0 * np.exp(-26.0 * cur_t) + 42.0
                kick = np.sin(2.0 * np.pi * np.cumsum(kf) / sr) * np.exp(-15.0 * cur_t) * 0.55

            hat = np.zeros_like(cur_t)
            if s % 4 == 2:
                hat = _pseudo_noise(len(cur_t), 300 + s) * np.exp(-34.0 * cur_t) * 0.20

            arp_f = root * arp_ratios[s % len(arp_ratios)] * 2.0
            arp = np.sin(2.0 * np.pi * arp_f * cur_t) * np.exp(-12.0 * cur_t) * 0.18

            mix[start:end] += bass + kick + hat + arp

        self._music_sound = self._to_sound(mix, volume=0.26)

    def set_volumes(self, music_volume: float, sfx_volume: float) -> None:
        self.music_volume = max(0.0, min(1.0, music_volume))
        self.sfx_volume = max(0.0, min(1.0, sfx_volume))
        if self._music_channel is not None:
            self._music_channel.set_volume(0.0 if self.muted else self.music_volume)

    def start_music(self) -> None:
        if not self.enabled or self._music_sound is None:
            return
        if self._music_channel is None:
            self._music_channel = pygame.mixer.Channel(0)
        if not self._music_channel.get_busy():
            self._music_channel.play(self._music_sound, loops=-1)
        self._music_channel.set_volume(0.0 if self.muted else self.music_volume)

    def toggle_mute(self) -> bool:
        self.muted = not self.muted
        if self._music_channel is not None:
            self._music_channel.set_volume(0.0 if self.muted else self.music_volume)
        return self.muted

    def play(self, name: str) -> None:
        if self.enabled and not self.muted and self.sfx_volume > 0.0 and name in self._sounds:
            snd = self._sounds[name]
            snd.set_volume(self.sfx_volume)
            snd.play()
