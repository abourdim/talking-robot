#!/usr/bin/env python3
"""Make the narration for one language: one clip per scene, word timings,
the full narration track, the scene timeline and subtitles.

    python video-src/make_audio.py fr  [workdir]

Reads  video-src/narration-<lang>.json
Writes <workdir>/scene-<id>.mp3, <workdir>/narration-<lang>.wav,
       video-src/timeline-<lang>.json, videos/kids-<lang>.srt
Needs  pip install edge-tts, and ffmpeg / ffprobe on PATH.
The text is sent to Microsoft's online voice service.
"""
import asyncio, json, pathlib, re, subprocess, sys
import edge_tts

LEAD, TAIL = 0.7, 1.0          # silence before and after each scene's speech
FIRST_LEAD = 1.6               # the intro shows the logo before speaking

here = pathlib.Path(__file__).resolve().parent
lang = sys.argv[1] if len(sys.argv) > 1 else "fr"
work = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else here / "build"
work.mkdir(parents=True, exist_ok=True)
cfg = json.loads((here / f"narration-{lang}.json").read_text(encoding="utf-8"))

MARK = re.compile(r"\{([\w-]+)\}")   # {name} before a word = an animation cue

def spoken(text):
    # what the voice should say, when it differs from what the screen shows
    for a, b in cfg.get("say", {"micro:bit": "micro bit"}).items():
        text = text.replace(a, b)
    return text

def shown(text):
    return MARK.sub("", text)

def letters(x):
    return re.sub(r"\W", "", x.lower())

def cue_times(marked, words):
    """Time of the word that follows each {name} marker, by counting letters
    (works whatever the language, and whatever the voice does with punctuation)."""
    sp = spoken(marked)
    marks, pos, plain = [], 0, ""
    for m in MARK.finditer(sp):
        plain += sp[pos:m.start()]; marks.append((m.group(1), len(letters(plain)))); pos = m.end()
    cues = {}
    for name, idx in marks:
        cum = 0
        for w in words:
            if cum >= idx:
                cues[name] = w["t"]; break
            cum += len(letters(w["w"]))
        else:
            print("  cue not found:", name)
    return cues

async def tts(text, out):
    com = edge_tts.Communicate(spoken(shown(text)), cfg["voice"], rate=cfg["rate"],
                               pitch=cfg["pitch"], boundary="WordBoundary")
    words, audio = [], bytearray()
    async for chunk in com.stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
        elif chunk["type"] == "WordBoundary":
            words.append({"w": chunk["text"], "t": chunk["offset"] / 1e7,
                          "d": chunk["duration"] / 1e7})
    out.write_bytes(audio)
    return words

def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(r.stdout.strip())

def srt_time(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

async def main():
    timeline, start = [], 0.0
    for i, sc in enumerate(cfg["scenes"]):
        clip = work / f"scene-{lang}-{sc['id']}.mp3"
        words = await tts(sc["text"], clip)
        speech = duration(clip)
        lead = FIRST_LEAD if i == 0 else LEAD
        dur = lead + speech + TAIL
        for w in words:
            w["t"] = round(w["t"] + lead, 3); w["d"] = round(w["d"], 3)
        cues = {k: round(v, 3) for k, v in cue_times(sc["text"], words).items()}
        timeline.append({"id": sc["id"], "start": round(start, 3), "dur": round(dur, 3),
                         "lead": lead, "speech": round(speech, 3), "text": shown(sc["text"]),
                         "cues": cues, "words": words})
        print(f"{sc['id']:<10} {speech:5.2f}s  -> scene {dur:5.2f}s  ({len(words)} words)")
        start += dur
    total = round(start, 3)

    # full narration track: each clip placed at its scene start + lead
    inputs, filt = [], []
    for i, sc in enumerate(timeline):
        inputs += ["-i", str(work / f"scene-{lang}-{sc['id']}.mp3")]
        ms = int(round((sc["start"] + sc["lead"]) * 1000))
        filt.append(f"[{i}:a]aresample=44100,adelay={ms}|{ms}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(len(timeline)))
    filt.append(f"{mix}amix=inputs={len(timeline)}:normalize=0,apad,atrim=0:{total}[out]")
    wav = work / f"narration-{lang}.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filt),
                    "-map", "[out]", "-ac", "2", "-ar", "44100", str(wav)], check=True)

    data = json.dumps({"lang": lang, "total": total, "scenes": timeline}, ensure_ascii=False, indent=1)
    (here / f"timeline-{lang}.json").write_text(data, encoding="utf-8")
    # same data as a script, so scenes.html can load it from file:// too
    (here / f"timeline-{lang}.js").write_text("window.TIMELINE = " + data + ";\n", encoding="utf-8")

    # subtitles: one cue per sentence, timed from the word boundaries
    cues = []
    for sc in timeline:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?…؟])\s+", sc["text"]) if s.strip()]
        words, k = sc["words"], 0
        for s in sentences:
            # take words until they cover the sentence's letters (robust to "!" tokens and split hyphens)
            need, got, first = len(letters(spoken(s))), 0, k
            while k < len(words) and got < need:
                got += len(letters(words[k]["w"])); k += 1
            chunk = words[first:k] or words[-1:]
            a = sc["start"] + chunk[0]["t"]; b = sc["start"] + chunk[-1]["t"] + chunk[-1]["d"] + 0.3
            cues.append((a, b, s))
    out = pathlib.Path(here.parent / "videos"); out.mkdir(exist_ok=True)
    (out / f"kids-{lang}.srt").write_text(
        "\n".join(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{s}\n" for i, (a, b, s) in enumerate(cues, 1)),
        encoding="utf-8")
    # WebVTT for the <track> on videos/index.html
    (out / f"kids-{lang}.vtt").write_text(
        "WEBVTT\n\n" + "\n".join(f"{srt_time(a).replace(',', '.')} --> {srt_time(b).replace(',', '.')}\n{s}\n"
                                 for a, b, s in cues), encoding="utf-8")
    print(f"total {total:.2f}s, wrote {wav}")

asyncio.run(main())
