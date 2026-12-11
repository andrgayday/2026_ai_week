"""Runs inside the Python environment that already has GigaAM installed."""

import json
import sys
from pathlib import Path


def main() -> None:
    wav, cache, output = map(Path, sys.argv[1:])
    try:
        import gigaam  # type: ignore[import-not-found]
    except ImportError:
        sys.exit(3)

    required = (
        "v4_rnnt.ckpt",
        "v4_rnnt_e2e_tokenizer.model",
        "v4_rnnt_raw_tokenizer.model",
        "vad.ckpt",
    )
    if not all((cache / filename).is_file() for filename in required):
        sys.exit(4)

    model = gigaam.load_model("v4_rnnt", device="cpu", language="ru", download_root=str(cache))
    result = model.transcribe_longform(
        str(wav), word_timestamps=True, vad_model_path=str(cache / "vad.ckpt")
    )["e2e"]
    segments = [
        {
            "start": round(segment.start, 3),
            "end": round(segment.end, 3),
            "text": segment.text,
            "words": [
                {"start": round(word.start, 3), "end": round(word.end, 3), "text": word.text}
                for word in segment.words or []
                if word.text.strip()
            ],
        }
        for segment in result.segments
        if segment.text.strip()
    ]
    output.write_text(json.dumps({"segments": segments}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
