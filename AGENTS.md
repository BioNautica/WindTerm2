# WindTerm2

WindTerm2 reconstructs WindTerm 2.7.0. The goal is readable, maintainable source that builds independently, preserves behavior and the application binary interface (ABI), and reproduces the shipped files byte for byte after agreed metadata exclusions. A successful build proves only that the code compiles and links.

## Human Responsibility

The human contributor is responsible for every submitted change, including AI-generated code. AI cannot assume that responsibility. Review the diff, understand the implementation, and verify its origin, licensing, and behavior before submitting it.

## AI-Assisted Development

AI assistance is encouraged for analysis, implementation, testing, and review. Check its conclusions against the source, reference binaries, and reproducible tests. Never cite an AI response as evidence.

- Make the smallest change that addresses the task. Leave unrelated code, formatting, and local changes alone.
- Reuse existing code and conventions. Extract common logic when callers share it. Avoid speculative abstractions, duplicate configuration, and unused options.
- Keep comments and project communications concise and in English. Explain non-obvious constraints and decisions.
- Add focused regression tests for changed behavior. Report what you ran, what failed, and what remains unverified.

## Reverse Engineering Guidelines

### Establish the baseline

- Record the reference file, architecture, and SHA-256. Match the disassembly database to that hash and any PDB to the image's GUID and age. Cite the module and RVA for observations.
- Reverse-engineer only WindTerm's own code, including its integration and extensions. For public libraries, check the shipped version against the pinned upstream commit, published patches, and embedded version strings or build paths. Record conflicts before changing the baseline.
- Reuse upstream source and preserve documented WindTerm patches. Replace transcribed library internals with upstream code. Attribute a difference to a private modification only when the evidence rules out upstream and build differences.

### Assess the evidence

Distinguish three levels of evidence for function semantics, structure layouts, calling conventions, and ownership:

- **Verified:** Cite the matching symbols, instructions, call sites, or reproducible observation that establishes the claim.
- **Inferred:** State the assumption, its supporting evidence, and what would confirm it.
- **Unknown:** Leave the question open. Identify the missing evidence and any work it blocks.

For example, a four-byte load at offset `0x20` establishes the access width and offset. It does not establish the field's name, signedness, or purpose.

### Read the assembly

- Resolve conflicts in favor of the original bytes and decoded instructions. Check call sites and object accesses before accepting decompiler types, parameters, or control flow.
- Establish each function's extent independently in both builds. On x64, cross-check `.pdata`, symbols, control flow, and adjacent entries. Follow shared exits, tail calls, cold blocks, and cleanup paths. The first `ret` may end only one path. Leave uncertain boundaries unverified.
- Check operand width, sign extension, branch conditions, and units together. For a 32-bit unsigned `n`, `n - 1 > 0x0fffffff` rejects zero and values above `0x10000000` (256 MiB). Test zero, the limit, and the next value.
- Trace a field through initialization, reads, writes, and cleanup across functions. Confirm size, alignment, offsets, and ownership before rebuilding dependent logic. Use `sizeof` and `offsetof` checks where applicable.

## Source Reconstruction

- Recover shared types, calling conventions, and helper contracts first. Trace each return value from the branch that produces it to the callers that consume it. Verify side effects and state transitions as well as return values.
- Exercise partial reads, retries, EOF, invalid lengths, allocation failures, and cleanup where applicable. For a resumed read, check which bytes survive a retry and when the state resets. Compare the same input sequence against the original when possible.
- Preserve call order, branch order, temporary lifetimes, and repeated field loads where the evidence supports them. Inspect macro expansion for repeated evaluation. Use register lifetimes and stack frames to test hypotheses about the source; several expressions can produce the same instructions.
- Recover Qt declarations, signals, slots, and properties. Let `moc` and the compiler generate metadata, template instances, and special members. Keep test harnesses separate from recovered application code.
- Defer renaming, helper extraction, and other cleanup that can change inlining or link order. Label inferred internal names as such, even when they reproduce the layout.
- Never invent a return value, add a stub, force a cast, remove a branch, or change a layout just to make a build pass. If a fix depends on an unresolved assumption, stop that part of the work and report it.

## Build and Dependencies

- Reuse the Makefile's `$@` dispatch, `tools/windows.py`, the shared drive mapping, and the package cache. Read source lists and settings from upstream build files where possible.
- Pin portable dependencies and SHA-256 hashes in `tools/packages.json`. Keep tools in `.toolchain/`, outputs in `build/`, and temporary files in the user's temporary directory.
- Do not install components, request elevation, or write outside the checkout and user-owned directories. If a required tool is unavailable, report the missing dependency.

## Binary Equivalence

### Diagnose differences in batches

1. Record the original and rebuild configurations separately: compiler and linker builds, SDK, CRT, dependencies, defines, packing, optimization, inlining, function folding, input order, and paths. For `/GL` objects, compare machine code after the `/LTCG` link.
2. Map corresponding functions by symbol, call relationships, and data references. Record both sizes and the first differing instruction. Group differences by cause. Equal lengths or instruction counts alone establish no match.
3. Fix missing behavior and shared layout or signature errors before tuning individual functions. Then check inlining, control flow, register allocation, and instruction scheduling. Change one build variable at a time to isolate its effect.
4. Locate the first layout shift before editing later functions. A single size change can move otherwise identical bodies and alter relative calls, `.rdata`, `.pdata`, and `.reloc`. Check object order, alignment, symbol order, and folding.
5. Build each related batch once. Run independent checks in parallel on those same artifacts. Record regressions, unmatched functions, and remaining differences. Mark subsequent edits unverified until rebuilt and retested.

### Report what was measured

Report ABI and export coverage, behavioral tests, normalized instruction matches, raw function bytes, and whole-file comparisons separately. Give counts and denominators for each metric. Identify any normalized operands and verify their targets. Exclude upstream library code from WindTerm reconstruction counts.

- Run `python -B tools/compare.py <reference> <rebuilt> --sections`. Report raw equality, masked equality, and remaining differences by section. Verify raw `.text` separately before claiming identical machine code.
- Explain each exclusion and disclose any use of `--ignore-signature` or `--normalize-msvc-rtti`. Test that nearby code and data changes remain detectable.
- Keep reference files unchanged. Never patch the output, copy machine code from the reference, fabricate padding or data, or widen a mask to hide a mismatch. Claim whole-file equivalence only when the complete masked files match.

## DCO

Follow [CONTRIBUTING.md](CONTRIBUTING.md). By signing off, the contributor certifies the origin of the contribution and the right to submit it under the applicable license. AI cannot make this certification. Never invent an identity or add a sign-off without the contributor's authorization.

Each commit requires a `Signed-off-by` trailer and a GPG or SSH signature. Verify the signature locally. GitHub must show **Verified** before merge. If signing fails, stop and report the error. Do not bypass signing or switch identities without approval.

## Git Restrictions

- Commit locally only when explicitly requested. Inspect the staged diff and include only the requested changes.
- Use a short summary followed by single-level bullets describing the changes. Keep test results out of commit messages. Include issue references when requested.
- Never publish code on the contributor's behalf. Leave pushes, remote tags, pull requests, merges to remote branches, and releases to the contributor.
- Do not rewrite history, discard local work, or change Git configuration without explicit authorization.
