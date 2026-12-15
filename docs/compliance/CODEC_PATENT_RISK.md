# Codecs et brevets

Consultation du 13 décembre 2026. Les pages officielles (ffmpeg.org/legal, aomedia.org, opus-codec.org, webmproject.org) sont inaccessibles depuis le réseau de qualification. Les mêmes textes ont été lus dans les dépôts des projets.

| Format | Texte | Redevance | Décision |
|---|---|---|---|
| AV1 | Alliance for Open Media Patent License 1.0 (PATENTS.md de SVT-AV1, `20678ab10402`) : licence de brevets gratuite, résiliée pour qui engage une action en brevet contre une implémentation AV1 | aucune | Format préféré. Chaque encodeur ou décodeur (SVT-AV1 BSD-3-Clause-Clear `0acc2fcb2747`, dav1d, libaom) reste à épingler dans l'image qui le porte. |
| VP8 / VP9 | « Additional IP Rights Grant (Patents) » de libvpx (`cc3273e0694e`), BSD (`8267348d5af1`) | aucune | Préféré. |
| Opus | COPYING de libopus (`01e1167d54a0`) : renvoie à des licences de brevets gratuites (Xiph, Microsoft, Broadcom) | déclarations individuelles non lues | UNKNOWN tant que les déclarations ne sont pas lues ; techniquement le choix audio par défaut. |
| H.264/AVC, H.265/HEVC, AAC | Pools de brevets ; la page légale de FFmpeg (`98e5606cf275`) signale le sujet | non lue | Refusé dans le profil strict : exclure les encodeurs H.264/HEVC/AAC (x264, x265, openh264, fdk-aac) des images commerciales. Ne garder que le décodage si un avis juridique le permet. |

## FFmpeg

- La licence de FFmpeg dépend de sa configuration (`ffmpeg/LICENSE.md`, `e6dc72d5665a`) : LGPL-2.1 par défaut, GPL avec `--enable-gpl`, et une build `--enable-nonfree` n'est pas redistribuable.
- Les images data, video, audio et api (`quay.io/jupyter/datascience-notebook@sha256:20cbe280…`) contiennent FFmpeg de conda-forge. Les options de compilation n'ont pas été lues, car l'image ne peut pas être tirée de quay.io depuis ce réseau.
- Pour les lire, lancer `ffmpeg -hide_banner -buildconf` dans le job « Workspace runtime E2E », qui tire déjà l'image. Ce n'est pas fait dans cette campagne : décision UNKNOWN.
- Règle du registre : refuser toute build contenant `--enable-nonfree`, et toute build `--enable-gpl` qui n'a pas d'archive source conservée.
