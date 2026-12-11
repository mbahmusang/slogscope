#!/usr/bin/env python3
"""Build the slogscope demo video (<3 min) with ffmpeg.

Segments: title -> problem -> terminal run -> HTML report (error storm)
-> HTML report (watchdog stall) -> closing. Captions burned in.
Sample logs are labelled synthetic on the closing card and in the repo.
"""
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
MEDIA = HERE / "media"
TMP = Path("/tmp/slogscope-video")
TMP.mkdir(exist_ok=True)
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SANS_R = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
W, H, FPS = 1920, 1080, 30


def run(cmd):
    print("+", " ".join(str(c) for c in cmd[:6]), "...")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-2000:]); raise SystemExit(r.returncode)


def textfile(name, text):
    p = TMP / name
    p.write_text(text)
    return p


def card(name, dur, lines, caption=None):
    """Dark title card; lines = [(text, size, y, font, color)]."""
    vf = []
    for text, size, y, font, color in lines:
        tf = textfile(f"{name}-{abs(hash(text)) % 99999}.txt", text)
        vf.append(
            f"drawtext=expansion=none:fontfile={font}:textfile={tf}:fontsize={size}:"
            f"fontcolor={color}:x=(w-text_w)/2:y={y}")
    if caption:
        vf.append(caption_filter(caption))
    run(["ffmpeg", "-y", "-f", "lavfi",
         "-i", f"color=c=0x14142b:s={W}x{H}:r={FPS}:d={dur}",
         "-vf", ",".join(vf), "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(TMP / f"{name}.mp4")])


def caption_filter(text):
    tf = textfile(f"cap-{abs(hash(text)) % 99999}.txt", text)
    return (f"drawbox=x=0:y=ih-110:w=iw:h=110:color=black@0.72:t=fill,"
            f"drawtext=expansion=none:fontfile={SANS}:textfile={tf}:fontsize=40:"
            f"fontcolor=white:x=(w-text_w)/2:y=h-78")


def image_seg(name, img, dur, caption):
    """Report screenshot, fitted to frame, slow zoom, caption bar."""
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
          f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=0xfafafa,"
          f"zoompan=z='min(zoom+0.0006,1.12)':d={dur * FPS}:"
          f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},"
          + caption_filter(caption))
    run(["ffmpeg", "-y", "-loop", "1", "-i", str(img), "-t", str(dur),
         "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(TMP / f"{name}.mp4")])


def terminal_seg(name, dur, caption):
    body = ("$ python3 slogscope.py samples/qemu-capture.slog "
            "--html report.html\n\n"
            + (TMP / "capture-term.txt").read_text())
    tf = textfile("term-body.txt", body)
    vf = (f"drawtext=expansion=none:fontfile={MONO}:textfile={tf}:fontsize=34:"
          f"fontcolor=0xd6deeb:x=90:y=110:line_spacing=14,"
          + caption_filter(caption))
    run(["ffmpeg", "-y", "-f", "lavfi",
         "-i", f"color=c=0x0d1117:s={W}x{H}:r={FPS}:d={dur}",
         "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(TMP / f"{name}.mp4")])


def qemu_seg(name, dur, caption):
    body = ("$ qemu-system-x86_64 -kernel ifs.bin -nographic   "
            "# QNX 8.0 image, SDP 8.0\n\n"
            "=== slogscope QNX 8.0 demo image ===\n"
            "[probe sev=4] slogscope-probe starting on QNX 8.0 target\n"
            "[probe sev=5] heartbeat seq=1 ok\n"
            "[probe sev=3] sensor channel 3 drift above threshold\n"
            "[probe sev=2] i2c-master: NACK from device 0x48 (attempt 1)\n"
            "[probe sev=1] watchdog: heartbeat lost, sensor-hub unresponsive\n"
            "[probe sev=4] sensor-hub restarted, heartbeat resumed\n"
            "=== SLOG2INFO DUMP BEGIN ===   (slog2info -s)\n"
            "Dec 11 22:09:31.828  slogscope_probe.4  health  0  1  "
            "watchdog: heartbeat lost\n"
            "=== DEMO DONE ===")
    tf = textfile("qemu-body.txt", body)
    vf = (f"drawtext=expansion=none:fontfile={MONO}:textfile={tf}:fontsize=32:"
          f"fontcolor=0xd6deeb:x=90:y=110:line_spacing=16,"
          + caption_filter(caption))
    run(["ffmpeg", "-y", "-f", "lavfi",
         "-i", f"color=c=0x0d1117:s={W}x{H}:r={FPS}:d={dur}",
         "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(TMP / f"{name}.mp4")])


# terminal output captured from a real run on the real QEMU capture
out = subprocess.run(
    ["python3", str(HERE / "slogscope.py"),
     str(HERE / "samples/qemu-capture.slog")],
    capture_output=True, text=True, check=True).stdout
(TMP / "capture-term.txt").write_text(out)

card("01-title", 8, [
    ("slogscope", 150, 330, SANS, "white"),
    ("QNX 8.0 slog2 health analyser — host tool + native probe", 52, 540, SANS_R, "0x9fd8ff"),
    ("QNX Global Hackathon 2026 · Developer Tooling & Host Tools",
     38, 640, SANS_R, "0xcccccc"),
])
card("02-problem", 11, [
    ("QNX targets log everything to slog2.", 54, 300, SANS, "white"),
    ("On the host you get thousands of lines.", 54, 390, SANS, "white"),
    ("Which process is failing? Did the watchdog stall?", 46, 540, SANS_R, "0x9fd8ff"),
    ("slogscope answers in one command.", 46, 620, SANS_R, "0x9fd8ff"),
])
qemu_seg("03-qemu", 20,
         "Native probe on QNX 8.0 in QEMU: heartbeats, error burst, watchdog gap")
terminal_seg("04-terminal", 18,
             "Real capture, one command: verdict DEGRADED, 6.0s gap, error burst")
image_seg("05-report-capture", MEDIA / "report-capture.png", 20,
          "HTML report on the real QEMU capture: severity, gaps, bursts, hotspots")
image_seg("06-report-stall", MEDIA / "report-stall.png", 16,
          "Synthetic sample: 14-second watchdog stall, bracketed by its events")
card("07-closing", 13, [
    ("slogscope", 90, 260, SANS, "white"),
    ("Host tool: pure Python 3, zero dependencies. Probe: C, SDP 8.0.", 44, 430, SANS_R, "0x9fd8ff"),
    ("github.com/mbahmusang/slogscope", 48, 540, SANS, "white"),
    ("QEMU capture is real; extra samples are labelled synthetic.",
     36, 680, SANS_R, "0xcccccc"),
    ("Export with slog2info -s from your QNX 8.0 target.", 36, 735, SANS_R, "0xcccccc"),
])

segs = ["01-title", "02-problem", "03-qemu", "04-terminal",
        "05-report-capture", "06-report-stall", "07-closing"]
lst = TMP / "list.txt"
lst.write_text("".join(f"file '{TMP / (s + '.mp4')}'\n" for s in segs))
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
     "-c", "copy", str(MEDIA / "demo.mp4")])
probe = subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
     "-of", "default=noprint_wrappers=1", str(MEDIA / "demo.mp4")],
    capture_output=True, text=True)
print(probe.stdout)
