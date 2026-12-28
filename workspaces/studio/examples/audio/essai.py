"""Fabrique un son trop faible, règle son volume, puis l'enregistre en Opus et en FLAC."""
import re
import subprocess


def ffmpeg(*options, niveau="error"):
    return subprocess.run(["ffmpeg", "-y", "-hide_banner", "-nostats", "-loglevel", niveau, *options],
                          check=True, capture_output=True, text=True).stderr


def volume(nom):
    return float(re.search(r"mean_volume: (-?[\d.]+) dB", ffmpeg("-i", nom, "-af", "volumedetect", "-f", "null", "-", niveau="info"))[1])


ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=5:sample_rate=48000", "-af", "volume=0.05", "-c:a", "pcm_s16le", "avant.wav")
for nom, codec in (("resultat.opus", "libopus"), ("resultat.flac", "flac")):
    ffmpeg("-i", "avant.wav", "-af", "loudnorm=I=-16:LRA=11:TP=-1.5", "-ar", "48000", "-c:a", codec, nom)
avant, apres = volume("avant.wav"), volume("resultat.opus")
print(f"Volume moyen : {avant:.1f} dB avant, {apres:.1f} dB après")
print("Fichiers enregistrés : resultat.opus et resultat.flac")
assert apres > avant + 10
