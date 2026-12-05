# Creative workbench deployment tools

This directory preserves the custom development tools for a Windows ARM64 ComfyUI workbench. Run commands here. Some original installers and graph builders execute on module import. Read them before running them.

| Component | Purpose |
|---|---|
| `purge_and_align_encoders.py`, `integrate_flux2_dev.py` | Inventory, safetensors schema checks, transactional replacement with a reviewed local source, native FLUX.2 asset acquisition and staged verification. The dispatcher checks SHA-256 before loading its resources. |
| `integrate_flux1_dev.py` | Historical three-line marker pointing to the replacement FLUX.2 implementation. |
| `work/creative-install` | Original FLUX Klein, SDXL, H3, Wan and ACE setup, workflow preparation, node-schema checks, Chinese labels and output decoding. |
| `work/quality-upgrade` | Image, video and music graph preparation, ranged downloads, native PowerShell SHA-256, serial submission and output verification. |
| `work/deployment-20261105/encoders` | Compatible Mistral encoder conversion, Qwen3-VL H3 acquisition and exact payload reconstruction. Includes pinned source metadata, per-tensor Mistral map and H3 fixtures. |
| `work/deployment-20261105/later-encoder-expansion` | Gemma conversion, per-tensor map and integration tests. The builder retains its original development filename `create_gemma_encoder.pending.py`. |
| `work/deployment-20261105/{flux2,illustrious,ltx}` | FLUX.2 component tests, Illustrious installer and LTX multi-part acquisition, graph authoring and validation. |
| `work/deployment-20261105/later-controlnet-union` | FLUX.2 dual-control graph generator and adapter integration. Obtain the upstream JLC dependency separately at commit `3de82c9acb8b10ae58451e129845fbc673ecbf52`. |
| `work/deployment-20261105/later-system-orchestration`, `finalization` | Reviewed stage sequences, model-copy preflight, exact graph binding, pacing audit, output verification and evidence assembly. |
| `work/cleanup-20261110` | Optional maintenance tools for validating the model registry, removing the creative app's two download caches and archiving four obsolete entries. The model retirement tool takes three explicit rollback file names. |

## Reproduction

The historical runtime was native ARM64 CPython 3.13 on Windows with PowerShell 7 on PATH. The default install tree is `%LOCALAPPDATA%/Programs/SparkAI`, with ComfyUI and `envs/creative` as siblings. Public Python sources using `_spark_root` accept `SPARKAI_ROOT`. Individual programs also accept component-specific CLI/configuration paths. The server endpoint is loopback port 8188.

Use the model source lock and converter constants to obtain matching upstream models under the relevant licenses. The build processes require the original native baseline and compatible upstream weights. Per-tensor maps describe layout and SHA. Some downstream components target locally converted files; use the appropriate conversion recipe rather than downloading a stale original checkpoint. Supply your own authorization for gated upstream downloads.

The complete public UI workflows and application integration are elsewhere in this repository. Historical graph builders can additionally require pinned external templates, node-schema exports from a running server, and input media. The real verification gates require fresh local generation, decoding and visual review. Machine-specific historical ledgers, proofs, media, logs and tokenizers are not bundled. Reconstruct dependency locations, private configuration and graph contracts for your installation before invoking deployment phases. The archived finalizers are tied to their respective historical model sets.

## Validation

Run `python -B verify_public_source.py` for offline CPU fixtures. `python -B purge_and_align_encoders.py --phase plan` verifies eight pinned resources without launching a model. Preserve the checkout's bytes for the content-addressed files. Hashes that bind transformed source files were recalculated together. Tests needing the separately installed ComfyUI logger and JLC snapshot are skipped when those sources are unavailable.

## Scope of this archive

The public package retains the current source of each substantive feature, dependency snapshots required by code (including the older H3 verifier in `backups/`), and the associated test fixtures. Superseded dispatchers, timestamped repair snapshots, hardwired shutdown authorizations, retry transcripts, process identities and one-use promotion scripts are omitted. The original third-party JLC and ComfyUI source and model data remain under their upstream terms. The public copy replaces personal paths, song examples and run identifiers. Its H3 reconstruction does not terminate a historical downloader.
