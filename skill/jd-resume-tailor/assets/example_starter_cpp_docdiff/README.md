# DocDiff: C++ Document Comparison CLI

A small C++17 command-line tool that compares two text documents line by line and reports what changed. It is a C++ take on the document-validation problem from my insurance document migration work: checking that a regenerated document matches the original.

## Features
- Line-based diff using the **longest common subsequence (LCS)** algorithm (dynamic programming, O(n·m)).
- `--ignore-ws` normalizes whitespace so formatting-only changes don't count as differences.
- `--summary` prints only counts and a similarity percentage.
- A generic **LRU cache** class (`std::list` + `std::unordered_map`, O(1) get/put) caches file contents.
- Exit codes like `diff`: 0 identical, 1 differences, 2 error.
- Unit tests for the diff, whitespace handling, edge cases, and LRU eviction.

## Build, test, run
```bash
make            # builds ./docdiff
make test       # builds and runs the unit tests
./docdiff samples/old.txt samples/new.txt
./docdiff --ignore-ws --summary samples/old.txt samples/new.txt
```

## Project layout
```
src/diff.hpp, src/diff.cpp   LCS diff, whitespace normalization, summary
src/lru_cache.hpp            generic LRU cache template
src/main.cpp                 CLI argument parsing and output
tests/test_main.cpp          assert-based unit tests
samples/                     two example insurance-style documents
```

## Ideas to extend (good interview talking points)
- Replace the O(n·m) table with Myers' O(ND) diff to handle large documents.
- Word-level diff for changed lines.
- Compare a folder of document pairs in parallel with `std::thread` and report the slowest pairs.
- Benchmark on real 50-page documents and add the timing to your resume.
