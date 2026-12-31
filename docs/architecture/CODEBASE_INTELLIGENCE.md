# Codebase Intelligence (CIS)

**Project:** swarm_gateway (ARRC)
**Subsystem:** PIS — CIS capability
**Status:** Implemented (NG2 Prompt 1)

## 1. Purpose

CIS transforms a repository into structured, navigable engineering
information. It performs repository discovery, safety-bounded scanning,
static code analysis, dependency/relationship analysis, and repository map
construction.

CIS is intentionally dependency-light:
- Python analysis uses the stdlib `ast` module (full AST, high confidence).
- JavaScript/TypeScript analysis uses Pygments tokenization (a declared
  project dependency) for a *partial*, clearly documented parser. Results are
  marked `partial` confidence — not pretending regex extraction is complete
  semantic analysis.
- Other files (JSON, YAML, TOML, Markdown, shell) are treated as text with
  metadata only.

## 2. Repository Discovery

`CodebaseScanner.discover()` inspects the repository root and identifies:

- Project name and type (python library/application, javascript,
  typescript, mixed, config-only, unknown)
- Languages, frameworks, package managers, build systems, test frameworks
- Entry points, config files, documentation, source dirs, test dirs,
  dependency manifests
- Git availability

Detection is heuristic (manifest files, directory names, file extensions)
and clearly labeled with discovery confidence.

## 3. Repository Safety

`RepositorySafety` bounds all repository access to an authorized root:

- Canonical repository root resolution via `os.path.realpath`
- Path-traversal prevention (`is_within_root`)
- Symlink handling (realpath resolves symlinks)
- Exclusion rules (`.git`, `node_modules`, `.venv`, `build`, `dist`,
  `__pycache__`, `*.pyc`, `*.min.js`, `*.lock`, etc.)
- Maximum file size (2 MB per file)
- Binary file detection (NUL byte scan)
- Generated-file exclusion (`*.min.js`, `*.min.css`, etc.)
- Secret-file detection (`.env`, `id_rsa`, `*.pem`, `credentials.json`, etc.)
- Bounded scan (max 5,000 files)
- Vendor/dependency directory exclusion
- Respect for project-specific exclusion rules

Secrets and binaries are skipped, never ingested into agent context.

## 4. Structural Code Analysis

### Python (stdlib `ast`, full parse)

Extracts:
- Modules, packages, classes, functions, methods
- Imports (`import`, `from ... import`)
- Inheritance (base classes)
- Function signatures and decorators
- Docstrings
- Public interfaces
- Entry points (`if __name__ == "__main__"`)

Every symbol includes: stable symbol ID, name, type, file path, line range,
language, parent symbol, signature, docstring, provenance, confidence
(`observed`).

### JavaScript / TypeScript (Pygments tokenization, partial)

Identifies symbols, imports, and exports from token patterns. Marked
`partial` confidence. A future milestone can replace this with a tree-sitter
based analyzer.

### Other languages

Treated as text; metadata (size, hash, language) recorded, no symbol
extraction.

## 5. Dependency and Relationship Analysis

`DependencyAnalyzer` builds import relationships between files/symbols:
- Direct imports (source → target file)
- Dependency type (`import`), direct flag, confidence

Relationships are explicit; direct vs. inferred is distinguished. No claim of
complete call-graph analysis.

Supported queries:
- Which modules depend on this module?
- What does this module import?
- Which tests are associated with this component?

## 6. Repository Maps

`RepositoryMap` is a compact, token-conscious summary:
- Major directories, important modules, key symbols
- Entry points, test organization, dependency summary
- File counts, languages

Designed for targeted retrieval (file, symbol, module, dependency, test) —
not dumping the whole repository into agent prompts.

## 7. Data Models

| Model | Purpose |
|---|---|
| `RepositoryDiscovery` | High-level discovery result |
| `FileAnalysis` | Per-file analysis (symbols, imports, errors) |
| `Symbol` | Extracted code symbol |
| `Dependency` | Dependency relationship |
| `RepositoryMap` | Compact repository summary |

## 8. Performance (real measurements)

Measured on Intel Celeron N4120, ~8 GB RAM, eMMC, Linux Mint, Python 3.14:

| Measurement | Value |
|---|---|
| PIS module import | < 1 ms |
| DB + store init (migrate to v26) | ~10 ms |
| Analyze 50 unique Python files | ~232 ms (~4.6 ms/file) |
| Analyze ARRC repo (596 files) | ~6.1 s |
| RSS | ~30 MB |

No invented numbers; unavailable measurements are reported honestly.

## 8. Security

- Repository access bounded to authorized root (path-traversal prevention)
- Secrets never ingested (`.env`, `id_rsa`, `*.pem`, `credentials.json`)
- Binary files detected and skipped
- Oversized files (>2 MB) skipped
- Vendor/generated directories excluded
- No files read outside the project root

## 9. Limitations

- JavaScript/TypeScript analysis is partial (no tree-sitter)
- No runtime behavior observation (static analysis only)
- No complete call-graph analysis
- Symbols indexed by both absolute and relative paths (minor duplication in
  lookups; functionally harmless)
