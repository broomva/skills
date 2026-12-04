"""Synthetic reproduction of the defect attempt-audit was built for.

A video-ingest step looks for captions, and only if a switch is on does it try
speech-to-text. With the switch off it falls through to the same empty result
as "tried and found nothing", so the caller cannot tell absence from
never-attempted. Shape only; no code from the original script.
"""


def load_transcript(video, allow_whisper, workdir):
    captions = video.get("captions")
    if captions:
        segments = parse_captions(captions)
        if segments:
            return join_segments(segments), segments
    if allow_whisper:
        segments = transcribe(video["audio"], workdir)
        if segments:
            return join_segments(segments), segments
    return "", []
