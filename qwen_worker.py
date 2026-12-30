"""Isolated Qwen3-TTS worker. One request at a time, one model load per book."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import warnings

os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                  HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
sys.dont_write_bytecode = True
STYLES = {
    "warm": "A warm adult woman narrating a story in standard Mandarin Chinese (Putonghua), "
            "clear and gentle with natural pauses, close studio recording.",
    "calm": "A calm adult man reading an audiobook in standard Mandarin Chinese (Putonghua). "
            "Resonant, unhurried, clear and expressive studio voice.",
}
REFERENCE = "窗外的风停了，远方的灯塔亮起来。让我们一起翻开这本书，听听海的故事。"


def main():
    header = json.loads(sys.stdin.buffer.readline())
    # Reserve stdout for the private pipe before importing third-party libraries.
    output = sys.stdout.buffer
    if header.get("extract"):
        sys.stdout = sys.stderr
    config = header["runtime"]
    voice = sys.argv[1]
    # A separate PyTorch installation may provide the CUDA build.
    import numpy as np
    import torch
    import torchaudio  # Load the matching torch extension before optional paths.
    sys.path[:0] = config.get("packages", [])
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel

    device = config.get("device", "cuda:0" if torch.cuda.is_available() else "cpu")
    dtype = torch.float32 if device == "cpu" else (
        torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)

    def load(path):
        return Qwen3TTSModel.from_pretrained(
            path, device_map=device, dtype=dtype, attn_implementation="sdpa",
            local_files_only=True)

    torch.manual_seed(42)
    if voice == "reference":
        # Reuse one conditioning prompt for all chapters, with or without a transcript.
        model = load(config["model"])
        def restore(saved):
            from qwen_tts import VoiceClonePromptItem
            codes = saved["codes"]
            if len(saved["embedding"]) != model.model.config.talker_config.hidden_size:
                raise ValueError("Incompatible speaker embedding")
            return [VoiceClonePromptItem(
                ref_spk_embedding=torch.tensor(saved["embedding"], dtype=torch.float32, device=device),
                ref_code=None if codes is None else torch.tensor(codes, dtype=torch.long, device=device),
                ref_text=saved["text"], x_vector_only_mode=codes is None, icl_mode=codes is not None)]

        if "profiles" in header:
            prompts = [restore(item) for item in header.pop("profiles")]
        elif "profile" in header:
            prompts = [restore(header.pop("profile"))]
        else:
            audio = np.frombuffer(base64.b64decode(header.pop("reference")), dtype="<i2")
            transcript = header.pop("transcript")
            prompt = model.create_voice_clone_prompt(
                ref_audio=(audio.astype(np.float32) / 32768, 24000),
                ref_text=transcript or None, x_vector_only_mode=not bool(transcript))
            del audio, transcript
            prompts = [prompt]
            if header.get("extract"):
                item = prompt[0]
                data = dict(version=1, embedding=item.ref_spk_embedding.detach().float().cpu().tolist(),
                            codes=None if item.ref_code is None else item.ref_code.detach().cpu().tolist(),
                            text=item.ref_text)
                output.write(b"\nPAGEVOX_PROFILE " + json.dumps(data, allow_nan=False).encode("ascii") + b"\n")
                output.flush()
                return

        def speak(text, slot=0):
            language = "Chinese" if any("\u4e00" <= ch <= "\u9fff" for ch in text) else "Auto"
            return model.generate_voice_clone(text=text, language=language,
                                              voice_clone_prompt=prompts[slot], max_new_tokens=1500)
    elif "base" in config and voice in STYLES:
        # Use only our synthesized reference. Reuse its conditioning for every chunk.
        import gc
        # Cache only the built-in synthetic reference, never user text or audio.
        cache = Path.cwd().parent / ".voices"
        cache.mkdir(exist_ok=True)
        source = str(Path(config["model"]).resolve()) + STYLES[voice] + REFERENCE
        ref = cache / (hashlib.sha256(source.encode()).hexdigest()[:24] + ".wav")
        if not ref.is_file():
            designer = load(config["model"])
            reference, rate = designer.generate_voice_design(
                text=REFERENCE, language="Chinese", instruct=STYLES[voice], max_new_tokens=420)
            del designer
            gc.collect()
            if device != "cpu":
                torch.cuda.empty_cache()
            sf.write("style.wav", reference[0], rate, subtype="PCM_16")
            os.replace("style.wav", ref)
        wave, rate = sf.read(ref, dtype="float32")
        model = load(config["base"])
        prompt = model.create_voice_clone_prompt(ref_audio=(wave, rate),
                                                 ref_text=REFERENCE)
        def speak(text):
            return model.generate_voice_clone(text=text, language="Chinese",
                                              voice_clone_prompt=prompt, max_new_tokens=1500)
    elif voice in STYLES:
        model = load(config["model"])

        def speak(text):
            return model.generate_voice_design(text=text, language="Chinese",
                                               instruct=STYLES[voice], max_new_tokens=1500)
    else:
        model = load(config["model"])
        def speak(text):
            language = "Chinese" if voice in ("Vivian", "Serena", "Uncle_Fu") else "Auto"
            return model.generate_custom_voice(text=text, language=language,
                                               speaker=voice, max_new_tokens=1500)

    for line in sys.stdin.buffer:
        packet = json.loads(line)
        samples, rate = speak(packet["text"], packet["slot"]) if isinstance(packet, dict) else speak(packet)
        audio = samples[0]
        if not np.isfinite(audio).all() or np.max(np.abs(audio)) < 0.0001:
            raise RuntimeError("No speech was produced")
        if len(audio) >= rate * 119:
            raise RuntimeError("Speech segment reached its token limit")
        sf.write("part.tmp", audio, rate, subtype="PCM_16", format="WAV")
        os.replace("part.tmp", "part.wav")


if __name__ == "__main__":
    warnings.filterwarnings("ignore", category=FutureWarning)
    main()
