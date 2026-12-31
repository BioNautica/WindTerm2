# WindTerm2

WindTerm2 reconstructs WindTerm 2.7.0. Preserve the original behavior and Application Binary Interface. A successful build proves only that the code compiles and links.

## Human Responsibility

The human contributor is responsible for every submitted change, including AI-generated code. AI cannot assume that responsibility. Review the diff, understand the implementation, and verify its origin, licensing, and behavior before submitting it.

## AI-Assisted Development

AI assistance is encouraged for analysis, implementation, testing, and review. Check its conclusions against the source, reference binaries, and reproducible tests. Never cite an AI response as evidence.

- Make the smallest change that addresses the task. Leave unrelated code, formatting, and local changes alone.
- Reuse existing code and conventions. Extract common logic when callers share it. Avoid speculative abstractions, duplicate configuration, and unused options.
- Keep comments and project communications concise and in English. Explain non-obvious constraints and decisions.
- Add focused regression tests for changed behavior. Report what you ran, what failed, and what remains unverified.

## Reverse Engineering Guidelines

Reverse-engineer only WindTerm's own code. For public third-party libraries, identify the version from release evidence and use the pinned upstream source. Preserve documented WindTerm patches. Replace existing transcriptions of library internals with upstream code instead of extending them.

Distinguish three levels of evidence for function semantics, structure layouts, calling conventions, and ownership:

- **Verified:** Cite the matching symbols, instructions, call sites, or reproducible observation that establishes the claim.
- **Inferred:** State the assumption, its supporting evidence, and what would confirm it.
- **Unknown:** Leave the question open. Identify the missing evidence and any work it blocks.

For example, a four-byte load at offset `0x20` establishes the access width and offset. It does not establish the field's name, signedness, or purpose.

Treat decompiler output as a starting point. Check callers, callees, and data accesses before assigning types or changing signatures. Never add a stub, invent a return value, force a cast, remove a branch, or change a layout just to make a build pass. If a fix depends on an unresolved assumption, stop that part of the work and report it.

## Build and Dependencies

- Reuse the Makefile's `$@` dispatch, `tools/windows.py`, the shared drive mapping, and the package cache. Read source lists and settings from upstream build files where possible.
- Pin portable dependencies and SHA-256 hashes in `tools/packages.json`. Keep tools in `.toolchain/`, outputs in `build/`, and temporary files in the user's temporary directory.
- Do not install components, request elevation, or write outside the checkout and user-owned directories. If a required tool is unavailable, report the missing dependency.

## Binary Equivalence

Aim for byte-identical output after justified build metadata exclusions. Keep the shipped files unchanged. Record the reference version, architecture, and build configuration. Distinguish the original toolchain from the one used for the rebuild.

1. Run `python -B tools/compare.py <reference> <rebuilt> --sections`. Report raw equality, masked equality, and the remaining differences by section.
2. Check source revisions, compiler and linker flags, input order, libraries, and build paths before changing the implementation.
3. Explain each additional exclusion. Test that nearby code and data changes remain detectable. Never patch the output, copy bytes from the reference, or widen a mask to hide an unexplained difference.
4. Report any use of `--ignore-signature` or `--normalize-msvc-rtti`. Verify raw `.text` separately before claiming identical machine code. A section match alone does not establish whole-file equivalence.

## DCO

Follow [CONTRIBUTING.md](CONTRIBUTING.md). By signing off, the contributor certifies the origin of the contribution and the right to submit it under the applicable license. AI cannot make this certification. Never invent an identity or add a sign-off without the contributor's authorization.

Each commit requires a `Signed-off-by` trailer and a GPG or SSH signature. Verify the signature locally. GitHub must show **Verified** before merge. If signing fails, stop and report the error. Do not bypass signing or switch identities without approval.

## Git Restrictions

- Commit locally only when explicitly requested. Inspect the staged diff and include only the requested changes.
- Use a short summary followed by single-level bullets describing the changes. Keep test results out of commit messages. Include issue references when requested.
- Never publish code on the contributor's behalf. Leave pushes, remote tags, pull requests, merges to remote branches, and releases to the contributor.
- Do not rewrite history, discard local work, or change Git configuration without explicit authorization.
