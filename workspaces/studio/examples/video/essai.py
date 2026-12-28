"""Fabrique une petite vidéo VP9 avec du son Opus, puis la relit et la convertit en AV1."""
import subprocess


def ffmpeg(*options):
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *options], check=True)


ffmpeg("-f", "lavfi", "-i", "testsrc2=duration=2:size=640x360:rate=24", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
       "-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", "-cpu-used", "8", "-deadline", "realtime", "-c:a", "libopus", "resultat.webm")
ffmpeg("-i", "resultat.webm", "-c:v", "libsvtav1", "-preset", "12", "-svtav1-params", "lp=2", "-c:a", "copy", "resultat-av1.webm")
for nom in ("resultat.webm", "resultat-av1.webm"):
    lu = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                         "stream=codec_name,width,height,nb_read_frames", "-of", "csv=p=0", nom],
                        capture_output=True, text=True, check=True).stdout.strip()
    print(nom, ":", lu)
    assert lu.endswith(",48"), lu
