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
    body = ("$ python3 slogscope.py samples/sample-error-storm.slog "
            "--html report.html\n\n"
            + (TMP / "storm-term.txt").read_text())
    tf = textfile("term-body.txt", body)
    vf = (f"drawtext=expansion=none:fontfile={MONO}:textfile={tf}:fontsize=34:"
          f"fontcolor=0xd6deeb:x=90:y=110:line_spacing=14,"
          + caption_filter(caption))
    run(["ffmpeg", "-y", "-f", "lavfi",
         "-i", f"color=c=0x0d1117:s={W}x{H}:r={FPS}:d={dur}",
         "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
         str(TMP / f"{name}.mp4")])


# terminal output captured from a real run
out = subprocess.run(
    ["python3", str(HERE / "slogscope.py"),
     str(HERE / "samples/sample-error-storm.slog")],
    capture_output=True, text=True, check=True).stdout
(TMP / "storm-term.txt").write_text(out)

card("01-title", 8, [
    ("slogscope", 150, 330, SANS, "white"),
    ("QNX 8.0 slog2 health analyser — host tool", 52, 540, SANS_R, "0x9fd8ff"),
    ("QNX Global Hackathon 2026 · Developer Tooling & Host Tools",
     38, 640, SANS_R, "0xcccccc"),
])
card("02-problem", 11, [
    ("QNX targets log everything to slog2.", 54, 300, SANS, "white"),
    ("On the host you get thousands of lines.", 54, 390, SANS, "white"),
    ("Which process is failing? Did the watchdog stall?", 46, 540, SANS_R, "0x9fd8ff"),
    ("slogscope answers in one command.", 46, 620, SANS_R, "0x9fd8ff"),
])
terminal_seg("03-terminal", 18,
             "One command: verdict, severity profile, hotspots, error bursts")
image_seg("04-report-storm", MEDIA / "report-storm.png", 22,
          "Self-contained HTML report: severity, boot timeline, hotspots, bursts")
image_seg("05-report-stall", MEDIA / "report-stall.png", 20,
          "Watchdog stall: a 14-second heartbeat gap, bracketed by its events")
card("06-closing", 13, [
    ("slogscope", 90, 260, SANS, "white"),
    ("Pure Python 3, zero dependencies. MIT licensed.", 44, 430, SANS_R, "0x9fd8ff"),
    ("github.com/mbahmusang/slogscope", 48, 540, SANS, "white"),
    ("Sample logs are labelled synthetic — point slogscope at a real",
     36, 680, SANS_R, "0xcccccc"),
    ("slog2info export from your QNX 8.0 target.", 36, 735, SANS_R, "0xcccccc"),
])

segs = ["01-title", "02-problem", "03-terminal",
        "04-report-storm", "05-report-stall", "06-closing"]
lst = TMP / "list.txt"
lst.write_text("".join(f"file '{TMP / (s + '.mp4')}'\n" for s in segs))
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
     "-c", "copy", str(MEDIA / "demo.mp4")])
probe = subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
     "-of", "default=noprint_wrappers=1", str(MEDIA / "demo.mp4")],
    capture_output=True, text=True)
print(probe.stdout)
