import numpy as np

from . import Audio, SynthesisError


def to_audio(samples, sample_rate: int) -> Audio:
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if samples.size == 0:
        raise SynthesisError("empty audio")
    if not np.isfinite(samples).all():
        raise SynthesisError("audio holds invalid samples")
    return Audio((np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes(), sample_rate)
