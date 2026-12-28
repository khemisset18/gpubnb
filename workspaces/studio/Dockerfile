# One image for the Data, AI, Video, Audio and Security Lab spaces of the free rental:
# the VS Code image that was already qualified, plus free tools only.
#  - no CUDA toolkit, cuDNN or PyTorch CUDA build (NVIDIA's licences are not free):
#    tinygrad (MIT) writes PTX itself and only needs the owner's display driver;
#  - ffmpeg is built with royalty-free codecs only (VP8/VP9, AV1, Opus, Vorbis, FLAC).
FROM ghcr.io/khemisset18/gpubnb-developer@sha256:d0030e51ed51cf763f821f5d0c8ca6a3a73ff4c9010d2f5a350318a07f3a4181 AS ffmpeg
USER root
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    nasm pkg-config xz-utils libvpx-dev libsvtav1enc-dev libdav1d-dev libopus-dev libvorbis-dev zlib1g-dev
RUN curl -fsSL https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz -o /tmp/ffmpeg.tar.xz \
 && echo "8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac  /tmp/ffmpeg.tar.xz" | sha256sum -c - \
 && mkdir /tmp/ffmpeg && tar -xJf /tmp/ffmpeg.tar.xz -C /tmp/ffmpeg --strip-components=1 \
 && cd /tmp/ffmpeg \
 && ./configure --prefix=/opt/ffmpeg --disable-autodetect --disable-doc --disable-debug --disable-network \
    --disable-ffplay --enable-zlib --enable-libvpx --enable-libsvtav1 --enable-libdav1d --enable-libopus --enable-libvorbis \
    --disable-encoders --disable-decoders --disable-parsers --disable-hwaccels --disable-bsfs \
    --enable-encoder=libvpx_vp8,libvpx_vp9,libsvtav1,libopus,libvorbis,flac,pcm_s16le,pcm_s24le,pcm_f32le,png,rawvideo,ffv1,wrapped_avframe \
    --enable-decoder=vp8,vp9,libdav1d,opus,vorbis,flac,pcm_s16le,pcm_s24le,pcm_f32le,png,rawvideo,ffv1,theora,wrapped_avframe \
    --enable-parser=vp8,vp9,av1,opus,vorbis,flac,png \
    --enable-bsf=vp9_superframe,vp9_superframe_split,av1_frame_merge,av1_metadata,extract_extradata,null \
 && make -j4 && make install && install -m 644 COPYING.LGPLv2.1 /opt/ffmpeg/COPYING.LGPLv2.1

FROM ghcr.io/khemisset18/gpubnb-developer@sha256:d0030e51ed51cf763f821f5d0c8ca6a3a73ff4c9010d2f5a350318a07f3a4181
USER root
COPY requirements.txt /tmp/requirements.txt
RUN echo "wireshark-common wireshark-common/install-setuid boolean false" | debconf-set-selections \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    libdav1d7 libopus0 libsvtav1enc1d1 libvorbisenc2 libvpx9 \
    python3-matplotlib python3-numpy python3-pandas python3-scipy python3-sklearn \
    radare2 tshark yara \
 && pip3 install --no-cache-dir --no-deps --require-hashes --break-system-packages -r /tmp/requirements.txt \
 && rm -rf /var/lib/apt/lists/* /root/.cache /tmp/requirements.txt
# Every opening sends the list of the editor's modules to the renter, and the instructions
# page loaded 26 MB of Mermaid diagrams. These modules have no use in these spaces.
RUN cd /usr/lib/code-server/lib/vscode/extensions \
 && rm -r mermaid-markdown-features ms-vscode.js-debug ms-vscode.js-debug-companion ms-vscode.vscode-js-profile-table \
    debug-auto-launch debug-server-ready github github-authentication microsoft-authentication
COPY --from=ffmpeg /opt/ffmpeg/bin/ /usr/local/bin/
COPY --from=ffmpeg /opt/ffmpeg/COPYING.LGPLv2.1 /usr/local/share/doc/ffmpeg/
COPY --chmod=755 space.sh /usr/local/bin/gpubnb-space
COPY --chmod=755 free-packages-check.sh /usr/local/share/gpubnb/free-packages-check.sh
COPY examples /opt/gpubnb/examples
RUN chmod -R a+rX /opt/gpubnb && /usr/local/share/gpubnb/free-packages-check.sh && node /usr/local/share/gpubnb/licence-check.js >/dev/null
ENV SVT_LOG=1
USER coder
ENTRYPOINT ["gpubnb-space"]
CMD ["data"]
