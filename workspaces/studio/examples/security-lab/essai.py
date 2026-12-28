"""Analyse trois fichiers fabriqués ici : un trafic réseau, un texte suspect et un programme."""
import shutil
import struct
import subprocess


def lancer(*commande):
    return subprocess.run(commande, check=True, capture_output=True, text=True).stdout


paquet = (b"\xff" * 6 + b"\x02\x00\x00\x00\x00\x01\x08\x00"
          + struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28, 0, 0, 64, 17, 0, bytes([10, 0, 0, 1]), bytes([10, 0, 0, 2]))
          + struct.pack("!HHHH", 1234, 5678, 8, 0))
with open("trafic.pcap", "wb") as fichier:
    fichier.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
    fichier.write(struct.pack("<IIII", 0, 0, len(paquet), len(paquet)) + paquet)
trafic = lancer("tshark", "-r", "trafic.pcap")
print("tshark :", trafic.strip())
assert "10.0.0.1" in trafic

with open("regle.yar", "w") as fichier:
    fichier.write('rule MotSuspect { strings: $mot = "mot-suspect-exemple" condition: $mot }\n')
with open("texte.txt", "w") as fichier:
    fichier.write("Ce fichier contient mot-suspect-exemple.\n")
trouve = lancer("yara", "regle.yar", "texte.txt")
print("yara :", trouve.strip())
assert "MotSuspect" in trouve

programme = lancer("r2", "-q", "-c", "iI", shutil.which("tshark"))
print("radare2 :", " ".join(programme.split()[:8]))
assert "elf" in programme.lower()
