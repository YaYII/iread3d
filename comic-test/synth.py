# -*- coding: utf-8 -*-
"""
synth.py —— 程序化配乐的工具箱（纯 numpy 物理建模，无模型、无采样）

    from synth import Mix, ks_pluck, bell, drone, boom, rain_layer, P
    m = Mix(dur=60.0)
    m.put(ks_pluck(P["D4"], 3.0), 4.2, pan=-0.3)
    m.put(rain_layer(12.0, 0.04), 0.0)
    m.render("score.wav")

六件乐器，都是解振动方程，不是"生成"出来的：
    ks_pluck    弦  —— Karplus-Strong 延迟线（行波在弦上往返，每次损失一点高频）
    bell        钟  —— 模态合成，非谐分音叠加（板的振动模态不是整数倍）
    drone       持续音 —— 谐波堆叠 + 极慢呼吸
    boom        鼓  —— 正弦扫频 + 指数衰减（膜张力松弛 → 频率下滑）
    rain_layer  雨  —— 频域整形噪声 + 稀疏水滴瞬态（雨是事件，不是音）
    make_ir / convolve  空间 —— 指数衰减噪声做脉冲响应，频域相乘

命令行自检：
    python3 synth.py            # 8 秒试听，逐个乐器过一遍
    python3 synth.py --check    # 只算不写，打印各乐器峰值/RMS
"""
import math
import sys
import wave

import numpy as np

SR = 44100                      # 采样率；再高对人耳没意义，电影的 48k 由 ffmpeg 重采样
DUR = 60.0                      # 默认总时长，按片子改

# ---- 五声音阶（D 宫）----
# 为什么用五声：任意两音叠在一起都没有小二度/三全音，随便挂音都不会"脏"。
# 做氛围配乐这是最省事的调式，不需要和声进行也不会跑调。
P = {
    "D2": 73.42, "A2": 110.00, "C3": 130.81, "D3": 146.83, "E3": 164.81,
    "F#3": 185.00, "A3": 220.00, "B3": 246.94,
    "D4": 293.66, "E4": 329.63, "F#4": 369.99, "A4": 440.00, "B4": 493.88,
    "D5": 587.33, "F#5": 739.99, "A5": 880.00,
}


def midi_hz(n):
    """MIDI 音高号 → 频率。P 表不够用时自己算。"""
    return 440.0 * 2.0 ** ((n - 69) / 12.0)


# ======================================================================
# 一、弦：Karplus-Strong
# ======================================================================
def ks_pluck(freq, dur=3.0, amp=0.30, bright=0.55, decay=2.2, seed=0):
    """弦振动的物理模型。

    机制：一段噪声灌进长度 SR/freq 的环形缓冲（这就是"弦长"），
    每绕一圈取当前样本与下一个样本的平均值再乘一个略小于 1 的增益。
    平均值 = 一阶低通 = 高频比低频衰减得快，这就是拨弦音色随时间变闷的原因。
    decay 是 T60（衰减 60 dB 所需秒数），直接换成每采样的环路增益，
    所以衰减是"算"出来的，不是包络涂出来的。

    bright 0..1  指甲硬度。1 = 脆亮（全频激励），0 = 指肉闷音（低通后激励）
    decay        2.0 左右像古琴余韵，0.5 以下像木鱼
    """
    r = np.random.default_rng(seed)
    n = max(2, int(round(SR / freq)))
    exc = r.uniform(-1.0, 1.0, n)
    # 一阶低通塑造激励 = 指甲/指肉的硬度
    a = 0.08 + 0.72 * (1.0 - bright)
    b = np.empty(n)
    acc = 0.0
    for i in range(n):
        acc += a * (exc[i] - acc)
        b[i] = acc
    b -= b.mean()                              # 去直流，否则会有低频"噗"

    length = int(dur * SR)
    y = np.empty(length)
    buf = b.copy()
    # 【关键】T60 要按"每采样"换算，不是"每周期"。
    # 按每周期算会得到 0.99 的增益，一圈掉 20%，7 ms 就衰完 —— 听着是咔哒不是音。
    damp = 0.001 ** (1.0 / max(1.0, decay * SR))
    pos, nxt = 0, 1 % n
    for i in range(length):
        cur = buf[pos]
        y[i] = cur
        buf[pos] = 0.5 * (cur + buf[nxt]) * damp
        pos = nxt
        nxt = (nxt + 1) % n

    k = int(0.006 * SR)                        # 起音 6 ms 淡入，削掉第一个样本的跳变
    y[:k] *= np.linspace(0.0, 1.0, k) ** 0.8
    tail = int(0.05 * SR)                      # 尾部 50 ms 淡出，防止截断声
    y[-tail:] *= np.linspace(1.0, 0.0, tail)
    return y * amp / max(1e-6, np.max(np.abs(y)))


# ======================================================================
# 二、钟/瓷：模态合成
# ======================================================================
# 这几条比值决定了"是不是钟"。整数倍（1:2:3:4:5）听起来是风琴，
# 真实板/钟的模态是非谐的，1:2.02:2.76:4.07:5.43 是铸钟的经典比例。
BELL_PARTIALS = ((1.00, 3.4, 1.00), (2.02, 2.0, 0.40), (2.76, 1.6, 0.28),
                 (4.07, 1.1, 0.15), (5.43, 0.75, 0.09))


def bell(freq, dur=4.0, amp=0.26, seed=0):
    """模态合成：几条非谐分音，各自衰不同的时间。
    高次分音衰得快（dec 小），所以音头亮、尾巴纯 —— 这就是"叮"的形状。"""
    r = np.random.default_rng(seed)
    t = np.arange(int(dur * SR)) / SR
    out = np.zeros_like(t)
    for ratio, dec, g in BELL_PARTIALS:
        out += g * np.sin(2 * np.pi * freq * ratio * t + r.uniform(0, 6.283)) * np.exp(-t / dec)
    k = int(0.010 * SR)                        # 敲击瞬态：10 ms 噪声，1.8 ms 衰完
    out[:k] += r.normal(0.0, 0.35, k) * np.exp(-np.arange(k) / (0.0018 * SR))
    tail = int(0.06 * SR)
    out[-tail:] *= np.linspace(1.0, 0.0, tail)
    return out * amp


# ======================================================================
# 三、持续音
# ======================================================================
def drone(freq, dur, amp=0.10, fade_in=4.0, fade_out=3.0):
    """谐波堆叠 + 0.055 Hz 的振幅呼吸。没有呼吸的持续音听起来像测试信号。"""
    t = np.arange(int(dur * SR)) / SR
    y = (0.55 * np.sin(2 * np.pi * freq * t)
         + 0.20 * np.sin(2 * np.pi * freq * 2 * t + 0.7)
         + 0.08 * np.sin(2 * np.pi * freq * 3 * t + 1.9)
         + 0.10 * np.sin(2 * np.pi * freq * 0.5 * t + 2.6))   # 下方八度，加厚度
    y *= 0.82 + 0.18 * np.sin(2 * np.pi * 0.055 * t)
    env = np.ones_like(t)
    fi = min(len(t), int(fade_in * SR))
    env[:fi] = np.linspace(0, 1, fi) ** 1.6
    fo = min(len(t), int(fade_out * SR))
    env[-fo:] = np.linspace(1, 0, fo) ** 1.3
    return y * env * amp


# ======================================================================
# 四、鼓点落拍
# ======================================================================
def boom(f0=92.0, f1=44.0, dur=1.8, amp=0.34):
    """低频落点：正弦扫频 + 指数衰减。
    鼓皮松掉的瞬间张力在降，所以频率从 f0 滑向 f1，时间常数 0.10 s。"""
    t = np.arange(int(dur * SR)) / SR
    f = f1 + (f0 - f1) * np.exp(-t / 0.10)
    ph = 2 * np.pi * np.cumsum(f) / SR          # 频率是变化的，相位必须积分，不能直接乘 t
    y = np.sin(ph) * np.exp(-t / 0.42)
    k = int(0.010 * SR)
    y[:k] *= np.linspace(0.0, 1.0, k)
    return y * amp


# ======================================================================
# 五、雨：噪声整形 + 稀疏事件
# ======================================================================
def colored_noise(n, lo, hi, tilt=0.0, seed=0):
    """频域整形：软带通 + 斜率。等价于一条线性滤波器，但不需要 scipy。"""
    r = np.random.default_rng(seed)
    w = r.normal(0, 1, n)
    W = np.fft.rfft(w)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    f[0] = 1e-6
    m = 1.0 / (1.0 + (lo / f) ** 4) / (1.0 + (f / hi) ** 4)
    m *= (np.maximum(f, 20.0) / 20.0) ** tilt
    return np.fft.irfft(W * m, n)


def rain_layer(dur, amp=0.10, seed=3, density=9):
    """雨不是"一段噪声"，是"底噪 + 事件"。
    base 是雨幕（900 Hz–10.5 kHz，负斜率），drops 是每秒 density 颗水滴瞬态。
    density 超过 ~40 就会糊成白噪声，失掉"颗"的存在感。"""
    n = int(dur * SR)
    base = colored_noise(n, 900.0, 10500.0, -0.15, seed)
    t = np.arange(n) / SR
    env = 0.74 + 0.26 * np.sin(2 * np.pi * 0.083 * t + 0.4)
    drops = np.zeros(n)
    r = np.random.default_rng(seed + 1)
    for i in r.integers(0, max(1, n - int(0.05 * SR)), int(dur * density)):
        k = int(r.uniform(0.012, 0.035) * SR)
        drops[i:i + k] += r.normal(0, 0.10, k) * np.exp(-np.arange(k) / (0.0035 * SR)) \
            * np.hanning(k)
    return (base * env * 0.85 + drops) * amp


# ======================================================================
# 六、空间：卷积混响
# ======================================================================
def make_ir(dur=3.0, decay=0.72, pre=0.020, seed=11):
    """脉冲响应 = 指数衰减噪声。加 pre-delay（声音到墙再回来要时间），
    再做高频吸收（空气和软表面吃高频），否则混响听起来像铁罐。
    归一化到单位能量，这样换 IR 长度不会改变响度。"""
    r = np.random.default_rng(seed)
    n = int(dur * SR)
    t = np.arange(n) / SR
    ir = r.normal(0, 1, n) * np.exp(-t / decay)
    IR = np.fft.rfft(ir)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    f[0] = 1.0
    IR /= (1.0 + (f / 3600.0) ** 1.5)
    ir = np.fft.irfft(IR, n)
    ir = np.concatenate([np.zeros(int(pre * SR)), ir])
    return ir / np.sqrt(np.sum(ir ** 2))


def convolve(x, ir):
    """频域相乘 = 时域卷积。线性时不变系统的定义式，没有近似。"""
    n = len(x) + len(ir) - 1
    nfft = 1 << (n - 1).bit_length()
    return np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)[:len(x)]


# ======================================================================
# 混音台
# ======================================================================
class Mix:
    """两条总线 + 摆位 + 母线。所有乐器都往这里 put，最后 render。"""

    def __init__(self, dur=DUR):
        self.dur = dur
        self.N = int(round(SR * dur))
        self.L = np.zeros(self.N)
        self.R = np.zeros(self.N)

    def put(self, sig, t0, pan=0.0, gain=1.0):
        """把一段信号放到 t0 秒处。pan -1 左 / 0 中 / +1 右（等功率）。"""
        i = int(t0 * SR)
        if i >= self.N:
            return
        n = min(len(sig), self.N - i)
        gl = math.cos((pan + 1) * math.pi / 4.0)
        gr = math.sin((pan + 1) * math.pi / 4.0)
        self.L[i:i + n] += sig[:n] * gain * gl
        self.R[i:i + n] += sig[:n] * gain * gr

    def master(self, wet=0.52, dry=0.66, air=9000.0,
               hp=55.0, lp=14000.0, drive=1.18, ceiling=0.89, ir=None):
        """母线：卷积混响 → 空气衰减 → 高通/低通 → 软限幅 → 归一化。

        wet/dry 是混响比例。dry 0.66 + wet 0.52 是"有空间但还听得清"的起点。
        drive 1.18 让 tanh 在峰值附近轻微压缩，起"胶水"作用；
        ceiling 0.89 留 ~1 dB 余量，AAC 编码和播放器的重采样都需要这点头顶空间。
        """
        if ir is None:
            ir = (make_ir(3.2, 0.78, 0.020, 21), make_ir(3.2, 0.78, 0.026, 22))
        wl = convolve(self.L, ir[0])
        wr = convolve(self.R, ir[1])
        l = self.L * dry + wl * wet
        r = self.R * dry + wr * wet

        def _shelf(ch, cutoff, power):
            W = np.fft.rfft(ch)
            f = np.fft.rfftfreq(len(ch), 1.0 / SR)
            f[0] = 1.0
            W /= (1.0 + (f / cutoff) ** power)
            return np.fft.irfft(W, len(ch))

        def _band(ch, h, lf):
            W = np.fft.rfft(ch)
            f = np.fft.rfftfreq(len(ch), 1.0 / SR)
            f[0] = 1.0
            W *= 1.0 / (1.0 + (h / f) ** 4) / (1.0 + (f / lf) ** 2)
            return np.fft.irfft(W, len(ch))

        if air:
            l, r = _shelf(l, air, 2), _shelf(r, air, 2)
        l, r = _band(l, hp, lp), _band(r, hp, lp)

        st = np.stack([l, r], axis=1)
        st /= max(1e-9, np.max(np.abs(st)))
        st = np.tanh(st * drive) * 0.86
        st /= max(1e-9, np.max(np.abs(st)))
        self.stereo = st * ceiling
        return self.stereo

    def render(self, path="score.wav", **kw):
        st = getattr(self, "stereo", None)
        if st is None:
            st = self.master(**kw)
        pcm = (st * 32767.0).astype("<i2")
        with wave.open(path, "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        rms = float(np.sqrt(np.mean(st ** 2)))
        print("WROTE %s  %.2fs  peak %.3f  rms %.4f (%.1f dBFS)" %
              (path, len(st) / SR, np.max(np.abs(st)), rms,
               20 * np.log10(max(rms, 1e-9))))
        return st


# ======================================================================
# 自检
# ======================================================================
def _demo(path="/tmp/synth_demo.wav"):
    """8 秒试听：雨 → 拨弦四音 → 钟 → 落点。用来判断音色对不对。
    故意把雨和 drone 压低，否则它们会盖住音符，试听就失去意义了。"""
    m = Mix(8.0)
    m.put(rain_layer(8.0, 0.022, 3, 9), 0.0)
    m.put(drone(P["D2"], 7.4, 0.045, 2.0, 2.0), 0.3)
    m.put(boom(96, 48, 2.0, 0.15), 0.05)
    for i, note in enumerate(("D4", "A3", "F#3", "D3")):
        m.put(ks_pluck(P[note], 2.6, 0.34, 0.55, 2.4, i), 0.9 + i * 0.95, -0.3 + 0.2 * i)
    m.put(bell(P["A5"], 4.0, 0.18, 9), 4.9, 0.2)
    m.put(bell(P["D5"], 3.6, 0.14, 10), 5.9, -0.2)
    return m.render(path, wet=0.34, dry=0.78)


def _check():
    r = np.random.default_rng(0)
    tests = {
        "ks_pluck D4": ks_pluck(P["D4"], 2.0, seed=1),
        "bell A5": bell(P["A5"], 3.0, seed=2),
        "drone D2": drone(P["D2"], 3.0, 0.1),
        "boom": boom(),
        "rain 6s": rain_layer(6.0, 0.1, 3, 9),
    }
    for k, v in tests.items():
        print("%-14s n=%6d  peak %.3f  rms %.1f dBFS" %
              (k, len(v), np.max(np.abs(v)),
               20 * np.log10(max(np.sqrt(np.mean(v ** 2)), 1e-9))))
    assert np.all(np.isfinite(r.normal(0, 1, 8))), "rng"


if __name__ == "__main__":
    if "--check" in sys.argv:
        _check()
    else:
        _demo()
