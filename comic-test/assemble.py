# -*- coding: utf-8 -*-
"""
合片：七镜 PNG 序列 → 单镜 mp4 → 拼接 → 叠字幕 → 混配乐 → 成片
用法： python3 assemble.py

镜 0 是舆图引子（6 s）：一张摊在暗桌上的旧图，镜头从整幅压到渡口。
然后**不再硬切进水面**：镜 8 从河上 70 米外、51 米高俯视整排临河房子，
一路降、一路右转，8 秒后落在 s7 第一帧那个机位上 —— s8 的末帧和 s7 的
首帧是同一帧，于是 0–38 s 是「舆图 6 + 一次 32 秒不切的开场」。
观众抱怨过的那一刀（5~6 s）就是被这一镜接掉的。

时间表：舆图 0–6 · 俯冲 6–14 · 渡口 14–38 · 空渡口 38–48
        · 夜读 48–58 · 离岸 58–70 · 字卡 70–75  →  75 s
配乐那边的 `OFF = 6.0`（引子）与 `SHIFT = 8.0`（俯冲）必须和这里对上。

2026-11-26 重排：s1（12 s 远景）+ s2（11 s 伞摊）换成 **s7 —— 渡口一镜到底
24 s**。它自带"水面 → 埠头 → 灯 → 岸 → 老人 → 走来的路人 → 全景"的完整叙事，
所以正片前半不再需要两个切点。新的顺序按**时间**排，不再按拍摄顺序：

    舆图 6 · s8 俯冲 8 · s7 黄昏雨中的渡口 24 · s3 入夜后的空渡口 10
         · s4 夜里灯下读书 10 · s5 夜里的离岸 12 · 字卡 5  →  75 s

天光因此是一条单调的线：黄昏 → 入夜 → 深夜，不会出现"黄昏跳白昼再跳夜"。
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FILM = os.path.join(HERE, "film")
SUBS = os.path.join(HERE, "subs")
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

FPS = 24
OFF = 6.0                 # 舆图引子的长度。正片全部往后推这么多。
SHOTS = [  # (编号, 帧数) —— 顺序就是成片顺序
    ("0", 144), ("8", 192), ("7", 576), ("3", 240), ("4", 240), ("5", 288),
    ("6", 120),
]

# 字幕时间表：名字, 起(秒), 时长, 淡入, 淡出
# 已含 OFF。片名压在 s7 开头那段推近水面的镜头上（画面慢、留白够）。
# **每一条都必须落在它说的那件事所在的那一镜里。** 上一版按六镜旧序排，
# l3/l4 落在第 3 镜的伞上、l5 落在第 4 镜的灯上、片尾压在第 5 镜的船尾 ——
# 字幕在讲一件画面里没有的事。镜界：s7 6–30、s3 30–40、s4 40–50、
# s5 50–62、字卡 62–67。
CUES = [
    ("title",     15.60, 5.60, 1.10, 1.10),   # s7 推近水面（和旧版同一帧号）
    ("tsub",      17.40, 4.20, 0.90, 1.10),
    ("l1",        23.50, 5.00, 0.90, 1.00),   # s7 泊着的空船
    ("l2",        30.60, 5.40, 0.90, 1.00),   # s7 一色靛青的伞
    ("l3",        49.20, 4.80, 0.90, 1.00),   # s4 账本，留一笔
    ("l4",        54.40, 4.00, 0.90, 1.00),   # s4 青瓷罩里的火苗
    ("l5",        60.60, 5.60, 1.00, 1.10),   # s5 船离岸，伞未还
    ("end_main",  70.60, 3.40, 0.80, 1.00),   # s6 字卡
    ("end_sub",   71.30, 2.70, 0.80, 1.00),
    ("end_credit", 71.90, 2.10, 0.70, 1.00),
]

TOTAL = 75.0


def run(cmd, desc):
    print("·", desc)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-2500:])
        sys.exit("FAILED: " + desc)


# 1) 每镜编码
clips = []
for sid, frames in SHOTS:
    src = os.path.join(FILM, "s%s" % sid, "f_%04d.png")
    dst = os.path.join(FILM, "s%s.mp4" % sid)
    have = len([f for f in os.listdir(os.path.join(FILM, "s%s" % sid)) if f.startswith("f_")])
    if have < frames:
        sys.exit("镜 %s 只有 %d/%d 帧，还没渲完" % (sid, have, frames))
    run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS),
         "-start_number", "1", "-i", src, "-frames:v", str(frames),
         "-c:v", "libx264", "-preset", "slow", "-crf", "17",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", dst],
        "编码 镜%s.mp4" % sid)
    clips.append(dst)

# 2) 拼接
lst = os.path.join(FILM, "list.txt")
with open(lst, "w") as f:
    for c in clips:
        f.write("file '%s'\n" % c)
base = os.path.join(FILM, "base.mp4")
run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
     "-i", lst, "-c", "copy", base], "拼接七镜")

# 3) 叠字幕 + 混音
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", base]
for name, start, dur, fin, fout in CUES:
    cmd += ["-loop", "1", "-t", "%.3f" % dur, "-i", os.path.join(SUBS, name + ".png")]
cmd += ["-i", os.path.join(HERE, "score.wav")]

parts = []
cur = "0:v"
for i, (name, start, dur, fin, fout) in enumerate(CUES):
    idx = i + 1
    parts.append(
        "[%d:v]format=rgba,fade=t=in:st=0:d=%.2f:alpha=1,"
        "fade=t=out:st=%.2f:d=%.2f:alpha=1,setpts=PTS-STARTPTS+%.3f/TB[o%d]"
        % (idx, fin, max(0.0, dur - fout), fout, start, i))
    nxt = "v%d" % i
    parts.append("[%s][o%d]overlay=0:0:eof_action=pass:shortest=0[%s]" % (cur, i, nxt))
    cur = nxt
parts.append("[%s]fade=t=out:st=%.2f:d=0.70[vout]" % (cur, TOTAL - 0.70))

cmd += ["-filter_complex", ";".join(parts),
        "-map", "[vout]", "-map", "%d:a" % (len(CUES) + 1),
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", "%.2f" % TOTAL, "-movflags", "+faststart",
        os.path.join(OUT, "chapter1_teaser_1080p.mp4")]
run(cmd, "叠字幕 + 混配乐")

# 4) 联系表：舆图 / 渡口进 / 渡口出 / 空渡口 / 夜读 / 离岸 / 字卡
run(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(OUT, "chapter1_teaser_1080p.mp4"),
     "-vf", "select='eq(n\\,8)+eq(n\\,170)+eq(n\\,420)+eq(n\\,880)"
            "+eq(n\\,1180)+eq(n\\,1450)+eq(n\\,1700)+eq(n\\,1780)',scale=640:-1,tile=4x2",
     "-frames:v", "1", os.path.join(OUT, "teaser_contact.png")], "生成联系表")

print("\nDONE →", os.path.join(OUT, "chapter1_teaser_1080p.mp4"))
