"""Ajustes na resposta SDP: é por ela que o PC manda no codificador do celular."""

from __future__ import annotations

import re

# Piso e partida altos porque é rede local: sem isso o navegador sobe de ~300 kbps devagar.
BITRATE_HINTS = "x-google-start-bitrate=4000;x-google-min-bitrate=1500;x-google-max-bitrate=8000"
H264_LEVEL = "2a"  # 4.2; o 3.1 oferecido por padrão limita 720p a 30 fps


def tune_answer(sdp: str) -> str:
    lines = sdp.split("\r\n")
    video_payloads = [
        match[1]
        for line in lines
        if (match := re.match(r"a=rtpmap:(\d+) (?:H264|VP8)/", line, re.IGNORECASE))
    ]
    with_fmtp = {m[1] for line in lines if (m := re.match(r"a=fmtp:(\d+) ", line))}
    result = []
    for line in lines:
        # Sem abs-send-time o aiortc não emite REMB, cujo estimador derruba a taxa com o
        # jitter do Wi-Fi; o navegador passa a controlar só por perda.
        if line.startswith("a=extmap:") and "abs-send-time" in line:
            continue
        if line.startswith("a=rtcp-fb:") and line.endswith("goog-remb"):
            continue
        fmtp = re.match(r"a=fmtp:(\d+) ", line)
        if fmtp and fmtp[1] in video_payloads:
            line = re.sub(
                r"(profile-level-id=[0-9a-fA-F]{4})[0-9a-fA-F]{2}", rf"\g<1>{H264_LEVEL}", line
            )
            line = f"{line};{BITRATE_HINTS}"
        result.append(line)
        rtpmap = re.match(r"a=rtpmap:(\d+) ", line)
        if rtpmap and rtpmap[1] in video_payloads and rtpmap[1] not in with_fmtp:
            result.append(f"a=fmtp:{rtpmap[1]} {BITRATE_HINTS}")
    return "\r\n".join(result)
