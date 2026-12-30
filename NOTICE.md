# Third-party notices

The image holds code and, through the NeuTTS package, voice presets of others. It holds no model weights.
Build the image locally on the machine that runs it. Do not push, save, export or copy it to anyone else:
that would redistribute those presets.

## NeuTTS (`neutts` 2.1.0) and NeuTTS Mini 1

- Code and model: NeuTTS Open License 1.1, © Neuphonic Limited. Commercial use is licensed only below
  1,000,000 USD annual revenue. The weights are gated on Hugging Face: each operator accepts the terms.
- Presets in the package: recordings from FLEURS (Google, CC BY 4.0) with FLoRes transcripts (Meta,
  CC BY-SA 4.0); `arthur` from the VCTK Corpus (Yamagishi, Veaux, MacDonald, CC BY 4.0); retired presets
  from Common Voice (CC0 1.0). The package's `neutts/voices/VOICES.md` names each recording and change.

## Pokka (`pokka-tts` 1.2.0) and Pokka Mini (`bgub/pokka`)

- Code and weights: Apache License 2.0, to the extent of the authors' rights. Includes Kyutai Mimi (CC BY 4.0).
- Presets come with the mounted model (`voices/ATTRIBUTION.md`). German `de`: Thorsten-Voice (Thorsten
  Müller, CC BY 4.0). English presets: CSTR VCTK, LibriSpeech (enhanced by Kyutai), Hi-Fi TTS (CC BY 4.0)
  and Kyutai voice donations and Voice-Zero (CC0 1.0).
- Text dictionaries: `assets/LICENSES.md` of the model.

## Other Python dependencies

Where supplied by the wheels, license files are in `site-packages/*.dist-info`.
The tokenizers wheel omits the license file. See [tokenizers](https://github.com/huggingface/tokenizers).
Wheels may bundle native code, including [libsndfile](https://github.com/libsndfile/libsndfile)
with LGPL components. Check upstream terms for each dependency.

## Authors and license

Pressimize, with Claude (Anthropic) as co-author. The code of this project is under the MIT License
([LICENSE](LICENSE)), which does not cover the third-party components listed here.
