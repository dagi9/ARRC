"""Codebase Intelligence (CIS) — repository discovery and static analysis.

CIS transforms a repository into structured, navigable engineering
information. It is intentionally dependency-light: Python analysis uses the
stdlib ``ast`` module; JavaScript/TypeScript analysis uses Pygments
tokenization (a declared project dependency) for a *partial*, clearly
documented parser rather than pretending regex extraction is complete
semantic analysis.

All analysis is:
- bounded in scope (max file size, bounded file count),
- safe (path-traversal prevention, symlink handling, exclusion rules),
- provenance-tracked (every extracted symbol records its source),
- confidence-annotated (observed vs. inferred vs. partial).

Unsupported languages and syntax are explicitly labeled rather than
fabricated into false understanding.
"""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import os
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


try:
    from pygments import lex
    from pygments.lexers import (
        JavascriptLexer,
        TypeScriptLexer,
        TextLexer,
    )
    from pygments.token import Name, Comment, String, Keyword

    _HAS_PYGMENTS = True
except Exception:  # pragma: no cover - pygments is a declared dependency
    _HAS_PYGMENTS = False


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class AnalysisConfidence(str, Enum):
    OBSERVED = "observed"      # directly extracted from source
    INFERRED = "inferred"      # derived by heuristic
    PARTIAL = "partial"        # partially parsed (e.g. TS/JS without tree-sitter)
    UNSUPPORTED = "unsupported"  # language/syntax not yet supported


class ProjectType(str, Enum):
    UNKNOWN = "unknown"
    PYTHON_LIBRARY = "python_library"
    PYTHON_APPLICATION = "python_application"
    JAVASCRIPT_APPLICATION = "javascript_application"
    TYPESCRIPT_APPLICATION = "typescript_application"
    MIXED = "mixed"
    CONFIG_ONLY = "config_only"


class SymbolType(str, Enum):
    MODULE = "module"
    PACKAGE = "package"
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    IMPORT = "import"
    VARIABLE = "variable"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class Symbol:
    """A single extracted code symbol."""

    symbol_id: str
    name: str
    symbol_type: SymbolType
    file_path: str
    language: str
    line_start: int
    line_end: int
    parent_symbol: Optional[str] = None  # symbol_id of enclosing symbol
    signature: Optional[str] = None
    docstring: Optional[str] = None
    imports: list[str] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    confidence: AnalysisConfidence = AnalysisConfidence.OBSERVED
    provenance: str = "static_analysis"

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol_id": self.symbol_id,
            "name": self.name,
            "symbol_type": self.symbol_type.value,
            "file_path": self.file_path,
            "language": self.language,
            "line_start": self.line_start,
            "line_end": self.line_end,
            "parent_symbol": self.parent_symbol,
            "signature": self.signature,
            "docstring": self.docstring,
            "imports": self.imports,
            "exports": self.exports,
            "confidence": self.confidence.value,
            "provenance": self.provenance,
        }


@dataclass
class Dependency:
    """A dependency relationship between two symbols/files."""

    source_symbol: str
    target_symbol: Optional[str] = None
    target_file: Optional[str] = None
    dependency_type: str = "import"  # import, call, inheritance, usage
    direct: bool = True
    confidence: AnalysisConfidence = AnalysisConfidence.OBSERVED


@dataclass
class FileAnalysis:
    """Analysis result for a single source file."""

    file_path: str
    language: str
    size_bytes: int
    content_hash: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    test_file: bool = False
    generated: bool = False
    binary: bool = False
    skipped: bool = False
    skip_reason: Optional[str] = None
    parse_errors: list[str] = field(default_factory=list)
    confidence: AnalysisConfidence = AnalysisConfidence.OBSERVED
    analyzed_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "language": self.language,
            "size_bytes": self.size_bytes,
            "content_hash": self.content_hash,
            "symbols": [s.to_dict() for s in self.symbols],
            "imports": self.imports,
            "exports": self.exports,
            "entry_points": self.entry_points,
            "test_file": self.test_file,
            "generated": self.generated,
            "binary": self.binary,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "parse_errors": self.parse_errors,
            "confidence": self.confidence.value,
            "analyzed_at": self.analyzed_at,
        }


@dataclass
class RepositoryDiscovery:
    """High-level repository discovery result."""

    repository_root: str
    project_name: str
    project_type: ProjectType
    languages: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    package_managers: list[str] = field(default_factory=list)
    build_systems: list[str] = field(default_factory=list)
    test_frameworks: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    config_files: list[str] = field(default_factory=list)
    documentation: list[str] = field(default_factory=list)
    source_dirs: list[str] = field(default_factory=list)
    test_dirs: list[str] = field(default_factory=list)
    dependency_manifests: list[str] = field(default_factory=list)
    git_available: bool = False
    git_branch: Optional[str] = None
    file_count: int = 0
    analyzed_file_count: int = 0
    skipped_file_count: int = 0
    discovery_confidence: AnalysisConfidence = AnalysisConfidence.OBSERVED


# ---------------------------------------------------------------------------
# Repository safety
# ---------------------------------------------------------------------------


class RepositorySafety:
    """Bounds repository access to an authorized root."""

    DEFAULT_EXCLUDES = [
        ".git",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        "build",
        "dist",
        "target",
        ".next",
        "out",
        "*.pyc",
        "*.pyo",
        "*.so",
        "*.dll",
        "*.exe",
        "*.min.js",
        "*.min.css",
        "*.lock",
        "package-lock.json",
        "poetry.lock",
        "Pipfile.lock",
        "coverage",
        ".coverage",
        ".tox",
    ]

    # Common secret-ish filenames that must never be ingested into context.
    SECRET_FILENAMES = [
        ".env",
        ".env.local",
        ".env.production",
        "secrets.json",
        "secrets.yaml",
        "id_rsa",
        "id_ed25519",
        "*.pem",
        "*.key",
        "credentials.json",
        "service-account.json",
    ]

    MAX_FILE_BYTES = 2_000_000  # 2 MB per file
    MAX_FILES = 5000  # bounded scan

    def __init__(
        self,
        repository_root: str,
        excludes: Optional[list[str]] = None,
        additional_secret_patterns: Optional[list[str]] = None,
    ) -> None:
        self.repository_root = os.path.realpath(repository_root)
        self.excludes = list(self.DEFAULT_EXCLUDES) + list(excludes or [])
        self.secret_patterns = list(self.SECRET_FILENAMES) + list(
            additional_secret_patterns or []
        )
        self._dir_excludes = [p for p in self.excludes if "*" not in p]
        self._pattern_excludes = [p for p in self.excludes if "*" in p]

    def is_within_root(self, path: str) -> bool:
        """True if ``path`` resolves to a location inside the repository root."""
        real = os.path.realpath(path)
        return real == self.repository_root or real.startswith(
            self.repository_root + os.sep
        )

    def is_excluded(self, path: str) -> bool:
        rel = os.path.relpath(os.path.realpath(path), self.repository_root)
        parts = Path(rel).parts
        # Directory excludes (any path component matches).
        for part in parts:
            if part in self._dir_excludes:
                return True
        # Glob pattern excludes.
        for pat in self._pattern_excludes:
            if fnmatch.fnmatch(rel, pat) or any(
                fnmatch.fnmatch(part, pat) for part in parts
            ):
                return True
        return False

    def is_secret(self, path: str) -> bool:
        name = os.path.basename(path)
        for pat in self.secret_patterns:
            if fnmatch.fnmatch(name, pat):
                return True
        return False

    def is_generated(self, path: str) -> bool:
        name = os.path.basename(path)
        generated = (
            "__init__.py",  # treated as package marker, not generated code
        )
        gen_patterns = ["*.min.js", "*.min.css", "*_pb2.py", "*_pb2i.py"]
        for pat in gen_patterns:
            if fnmatch.fnmatch(name, pat):
                return True
        return False

    def is_binary(self, path: str) -> bool:
        try:
            with open(path, "rb") as f:
                chunk = f.read(8192)
            return b"\x00" in chunk
        except OSError:
            return True

    def is_oversized(self, path: str) -> bool:
        try:
            return os.path.getsize(path) > self.MAX_FILE_BYTES
        except OSError:
            return True


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------


LANGUAGE_BY_EXTENSION: dict[str, str] = {
    ".py": "python",
    ".pyw": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".md": "markdown",
    ".markdown": "markdown",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".cfg": "ini",
    ".ini": "ini",
    ".toml": "toml",
}


def detect_language(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return LANGUAGE_BY_EXTENSION.get(ext, "text")


# ---------------------------------------------------------------------------
# Python AST analyzer
# ---------------------------------------------------------------------------


class PythonASTAnalyzer:
    """AST-based analyzer for Python source files."""

    def analyze(self, file_path: str, source: str) -> FileAnalysis:
        analysis = FileAnalysis(
            file_path=file_path,
            language="python",
            size_bytes=len(source.encode("utf-8")),
            content_hash=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            analyzed_at=_now(),
        )
        try:
            tree = ast.parse(source, filename=file_path)
        except SyntaxError as exc:
            analysis.parse_errors.append(f"syntax error: {exc}")
            analysis.confidence = AnalysisConfidence.PARTIAL
            return analysis

        visitor = _PythonSymbolVisitor(file_path)
        visitor.visit(tree)
        analysis.symbols = visitor.symbols
        analysis.imports = visitor.imports
        analysis.exports = visitor.exports
        analysis.entry_points = visitor.entry_points
        analysis.confidence = AnalysisConfidence.OBSERVED
        return analysis


class _PythonSymbolVisitor(ast.NodeVisitor):
    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        self.symbols: list[Symbol] = []
        self.imports: list[str] = []
        self.exports: list[str] = []
        self.entry_points: list[str] = []
        self._symbol_counter = 0
        self._stack: list[str] = []

    def _new_id(self, name: str) -> str:
        self._symbol_counter += 1
        return f"sym-{hashlib.sha256((self.file_path + name + str(self._symbol_counter)).encode()).hexdigest()[:12]}"

    def visit_Module(self, node: ast.Module) -> None:
        module_id = self._new_id(os.path.basename(self.file_path))
        self.symbols.append(
            Symbol(
                symbol_id=module_id,
                name=os.path.basename(self.file_path),
                symbol_type=SymbolType.MODULE,
                file_path=self.file_path,
                language="python",
                line_start=1,
                line_end=getattr(node, "end_lineno", 1) or 1,
                confidence=AnalysisConfidence.OBSERVED,
            )
        )
        # Detect common entry points.
        for item in node.body:
            if isinstance(item, ast.If) and _is_name_compare(
                item.test, "__name__", "__main__"
            ):
                self.entry_points.append("module_main")
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        parent = self._stack[-1] if self._stack else None
        symbol_id = self._new_id(node.name)
        bases = []
        for base in node.bases:
            bases.append(_base_name(base))
        self.symbols.append(
            Symbol(
                symbol_id=symbol_id,
                name=node.name,
                symbol_type=SymbolType.CLASS,
                file_path=self.file_path,
                language="python",
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                parent_symbol=parent,
                signature="class " + node.name + "(" + ", ".join(bases) + ")",
                docstring=ast.get_docstring(node),
                confidence=AnalysisConfidence.OBSERVED,
            )
        )
        self._stack.append(symbol_id)
        self.generic_visit(node)
        self._stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node, SymbolType.FUNCTION)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node, SymbolType.METHOD if self._stack else SymbolType.FUNCTION)

    def _visit_function(self, node, symbol_type: SymbolType) -> None:
        parent = self._stack[-1] if self._stack else None
        symbol_id = self._new_id(node.name)
        args = [a.arg for a in node.args.args]
        signature = (
            "def "
            + node.name
            + "("
            + ", ".join(args)
            + ")"
            + (" -> " + _annotation(node.returns) if node.returns else "")
        )
        decorators = [_decorator_name(d) for d in node.decorator_list]
        self.symbols.append(
            Symbol(
                symbol_id=symbol_id,
                name=node.name,
                symbol_type=symbol_type,
                file_path=self.file_path,
                language="python",
                line_start=node.lineno,
                line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                parent_symbol=parent,
                signature=signature,
                docstring=ast.get_docstring(node),
                confidence=AnalysisConfidence.OBSERVED,
            )
        )
        if any(d in ("__main__",) for d in decorators):
            self.entry_points.append(symbol_id)
        self._stack.append(symbol_id)
        self.generic_visit(node)
        self._stack.pop()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(alias.name)
            self.symbols.append(
                Symbol(
                    symbol_id=self._new_id("import:" + alias.name),
                    name=alias.name,
                    symbol_type=SymbolType.IMPORT,
                    file_path=self.file_path,
                    language="python",
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                    confidence=AnalysisConfidence.OBSERVED,
                )
            )

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        for alias in node.names:
            self.imports.append(module + "." + alias.name if module else alias.name)
            self.symbols.append(
                Symbol(
                    symbol_id=self._new_id("import:" + module + "." + alias.name),
                    name=alias.name,
                    symbol_type=SymbolType.IMPORT,
                    file_path=self.file_path,
                    language="python",
                    line_start=node.lineno,
                    line_end=getattr(node, "end_lineno", node.lineno) or node.lineno,
                    confidence=AnalysisConfidence.OBSERVED,
                )
            )


def _is_name_compare(node, left: str, right: str) -> bool:
    return (
        isinstance(node, ast.Compare)
        and isinstance(node.left, ast.Name)
        and node.left.id == left
        and len(node.ops) == 1
        and isinstance(node.ops[0], ast.Eq)
        and len(node.comparators) == 1
        and isinstance(node.comparators[0], ast.Constant)
        and node.comparators[0].value == right
    )


def _base_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return "?"


def _annotation(node) -> Optional[str]:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    return "annotation"


def _decorator_name(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return "decorator"


# ---------------------------------------------------------------------------
# JavaScript / TypeScript partial analyzer (Pygments tokenization)
# ---------------------------------------------------------------------------


class JSTSAnalyzer:
    """Partial analyzer for JavaScript/TypeScript using Pygments tokens.

    This is explicitly *partial*: it identifies symbols and imports/exports
    from token patterns without building a full AST. Results are marked
    ``PARTIAL`` confidence. A future milestone can replace this with a
    tree-sitter-based analyzer.
    """

    def analyze(self, file_path: str, source: str, language: str) -> FileAnalysis:
        analysis = FileAnalysis(
            file_path=file_path,
            language=language,
            size_bytes=len(source.encode("utf-8")),
            content_hash=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            analyzed_at=_now(),
        )
        if not _HAS_PYGMENTS:
            analysis.parse_errors.append("pygments unavailable")
            analysis.confidence = AnalysisConfidence.UNSUPPORTED
            return analysis
        try:
            lexer = (
                TypeScriptLexer()
                if language == "typescript"
                else JavascriptLexer()
            )
            tokens = list(lex(source, lexer))
        except Exception as exc:  # pragma: no cover - defensive
            analysis.parse_errors.append(f"tokenization error: {exc}")
            analysis.confidence = AnalysisConfidence.PARTIAL
            return analysis

        symbols: list[Symbol] = []
        imports: list[str] = []
        exports: list[str] = []
        counter = 0

        def tok_kind(tt) -> str:
            return str(tt)

        for idx, (ttype, value) in enumerate(tokens):
            kind = tok_kind(ttype)
            if "Name" in kind and value and value[0].isalpha():
                # Heuristic symbol capture; not a real AST.
                counter += 1
                sym_id = f"sym-{hashlib.sha256((file_path+value+str(counter)).encode()).hexdigest()[:12]}"
                line = source[: source.find(value) if value in source else 0].count(
                    "\n"
                ) + 1
                symbols.append(
                    Symbol(
                        symbol_id=sym_id,
                        name=value,
                        symbol_type=SymbolType.VARIABLE,
                        file_path=file_path,
                        language=language,
                        line_start=line,
                        line_end=line,
                        confidence=AnalysisConfidence.PARTIAL,
                    )
                )
            if "Keyword.Name" in kind or value in ("import", "export"):
                pass

        # Crude import/export detection from raw text.
        for m in re.finditer(
            r"^\s*import\s+(?:[^;]*from\s+)?['\"]([^'\"]+)['\"]", source, re.M
        ):
            imports.append(m.group(1))
        for m in re.finditer(
            r"^\s*export\s+(?:default\s+)?(?:function|class|const|let|var)\s+([A-Za-z_]\w*)",
            source,
            re.M,
        ):
            exports.append(m.group(1))

        analysis.symbols = symbols
        analysis.imports = imports
        analysis.exports = exports
        analysis.confidence = AnalysisConfidence.PARTIAL
        return analysis


# ---------------------------------------------------------------------------
# Generic text analyzer (non-code files)
# ---------------------------------------------------------------------------


class TextAnalyzer:
    def analyze(self, file_path: str, source: str, language: str) -> FileAnalysis:
        return FileAnalysis(
            file_path=file_path,
            language=language,
            size_bytes=len(source.encode("utf-8")),
            content_hash=hashlib.sha256(source.encode("utf-8")).hexdigest(),
            symbols=[],
            imports=[],
            exports=[],
            confidence=AnalysisConfidence.OBSERVED,
            analyzed_at=_now(),
        )


# ---------------------------------------------------------------------------
# Dependency analysis
# ---------------------------------------------------------------------------


class DependencyAnalyzer:
    """Builds a dependency model from per-file analyses."""

    def __init__(self) -> None:
        self.dependencies: list[Dependency] = []

    def add_file_imports(
        self, source_file: str, imports: list[str], symbol_index: dict[str, str]
    ) -> None:
        for imp in imports:
            direct = self._is_direct(imp, symbol_index)
            self.dependencies.append(
                Dependency(
                    source_symbol=source_file,
                    target_symbol=None,
                    target_file=imp,
                    dependency_type="import",
                    direct=direct,
                    confidence=AnalysisConfidence.OBSERVED,
                )
            )

    @staticmethod
    def _is_direct(imp: str, symbol_index: dict[str, str]) -> bool:
        # Heuristic: direct if the import target resolves to a known symbol/file.
        return imp in symbol_index or any(
            imp.endswith("." + s) for s in symbol_index
        )

    def to_dicts(self) -> list[dict[str, Any]]:
        return [
            {
                "source_symbol": d.source_symbol,
                "target_symbol": d.target_symbol,
                "target_file": d.target_file,
                "dependency_type": d.dependency_type,
                "direct": d.direct,
                "confidence": d.confidence.value,
            }
            for d in self.dependencies
        ]


# ---------------------------------------------------------------------------
# Repository map builder
# ---------------------------------------------------------------------------


@dataclass
class RepositoryMap:
    """Compact, token-conscious summary of a repository."""

    repository_root: str
    project_name: str
    major_directories: list[str] = field(default_factory=list)
    important_modules: list[str] = field(default_factory=list)
    key_symbols: list[str] = field(default_factory=list)
    entry_points: list[str] = field(default_factory=list)
    test_organization: list[str] = field(default_factory=list)
    dependency_summary: list[dict[str, Any]] = field(default_factory=list)
    file_count: int = 0
    analyzed_count: int = 0
    languages: list[str] = field(default_factory=list)


def build_repository_map(
    discovery: RepositoryDiscovery,
    analyses: dict[str, FileAnalysis],
    dependencies: list[Dependency],
) -> RepositoryMap:
    rmap = RepositoryMap(
        repository_root=discovery.repository_root,
        project_name=discovery.project_name,
        major_directories=sorted(set(discovery.source_dirs + discovery.test_dirs)),
        entry_points=discovery.entry_points,
        test_organization=sorted(discovery.test_dirs),
        file_count=discovery.file_count,
        analyzed_count=discovery.analyzed_file_count,
        languages=discovery.languages,
    )
    # Important modules: files with many symbols or entry points.
    scored = sorted(
        analyses.values(),
        key=lambda a: len(a.symbols) + (5 if a.entry_points else 0),
        reverse=True,
    )[:20]
    rmap.important_modules = [a.file_path for a in scored if a.symbols or a.entry_points]
    rmap.key_symbols = [
        s.name for a in scored for s in a.symbols[:5]
    ][:50]
    rmap.dependency_summary = [d for d in dependencies[:50]]
    return rmap


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# CIS scanner orchestrator
# ---------------------------------------------------------------------------


class CodebaseScanner:
    """Orchestrates repository discovery, safety, analysis, and mapping."""

    def __init__(
        self,
        repository_root: str,
        safety: Optional[RepositorySafety] = None,
        max_files: int = RepositorySafety.MAX_FILES,
    ) -> None:
        self.repository_root = os.path.realpath(repository_root)
        self.safety = safety or RepositorySafety(repository_root)
        self.max_files = max_files
        self.python_analyzer = PythonASTAnalyzer()
        self.jsts_analyzer = JSTSAnalyzer()
        self.text_analyzer = TextAnalyzer()
        self.dependency_analyzer = DependencyAnalyzer()

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def discover(self) -> RepositoryDiscovery:
        """Discover repository structure without deep file analysis."""
        root = self.repository_root
        discovery = RepositoryDiscovery(
            repository_root=root,
            project_name=os.path.basename(root) or root,
            project_type=ProjectType.UNKNOWN,
        )
        config_files: list[str] = []
        source_dirs: list[str] = []
        test_dirs: list[str] = []
        dep_manifests: list[str] = []
        languages: set[str] = set()
        frameworks: set[str] = set()
        package_managers: set[str] = set()
        entry_points: set[str] = set()
        documentation: list[str] = []
        file_count = 0

        # Top-level manifest detection (read directly, not via full scan).
        top_files = []
        try:
            top_files = [
                os.path.join(root, name)
                for name in os.listdir(root)
                if os.path.isfile(os.path.join(root, name))
            ]
        except OSError:
            pass

        pyproject = os.path.join(root, "pyproject.toml")
        setup_py = os.path.join(root, "setup.py")
        setup_cfg = os.path.join(root, "setup.cfg")
        package_json = os.path.join(root, "package.json")
        tsconfig = os.path.join(root, "tsconfig.json")
        requirements = os.path.join(root, "requirements.txt")
        pytest_cfg = os.path.join(root, "pytest.ini")
        conftest = os.path.join(root, "conftest.py")

        def _read_top(path: str) -> str:
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    return f.read(200_000)
            except OSError:
                return ""

        if os.path.exists(pyproject):
            content = _read_top(pyproject)
            config_files.append(pyproject)
            dep_manifests.append(pyproject)
            package_managers.add("pip")
            languages.add("python")
            if "poetry" in content:
                package_managers.add("poetry")
            if "flask" in content or "fastapi" in content:
                frameworks.add("web_framework")
            if "pytest" in content:
                discovery.test_frameworks = ["pytest"]
            if "console_scripts" in content or "[project.scripts]" in content:
                entry_points.add("console_scripts")

        if os.path.exists(setup_py) or os.path.exists(setup_cfg):
            config_files.append(setup_py or setup_cfg)
            dep_manifests.append(setup_py or setup_cfg)
            package_managers.add("pip")
            languages.add("python")

        if os.path.exists(package_json):
            content = _read_top(package_json)
            config_files.append(package_json)
            dep_manifests.append(package_json)
            package_managers.add("npm")
            languages.add("javascript")
            deps = self._extract_json_keys(content, ("dependencies", "devDependencies"))
            frameworks |= set(deps)
            if "react" in content.lower():
                frameworks.add("react")
            if "typescript" in content.lower() or os.path.exists(tsconfig):
                languages.add("typescript")

        if os.path.exists(requirements):
            config_files.append(requirements)
            dep_manifests.append(requirements)
            package_managers.add("pip")

        if os.path.exists(pytest_cfg) or os.path.exists(conftest):
            discovery.test_frameworks = ["pytest"]

        # Detect source/test directories by name (top-level only).
        for name in os.listdir(root):
            full = os.path.join(root, name)
            if not os.path.isdir(full) or self.safety.is_excluded(full):
                continue
            low = name.lower()
            if low in ("src", "lib", "app", "source"):
                source_dirs.append(name)
            if low in ("tests", "test", "testing", "__tests__", "spec"):
                test_dirs.append(name)
            if low in ("docs", "documentation"):
                documentation.extend(self._list_files(full, limit=20))

        discovery.languages = sorted(languages)
        discovery.frameworks = sorted(frameworks)
        discovery.package_managers = sorted(package_managers)
        discovery.build_systems = sorted(
            set(["setuptools"] if (os.path.exists(setup_py) or os.path.exists(pyproject)) else [])
            | ({"npm"} if package_json in top_files or any(p.endswith("package.json") for p in top_files) else set())
        )
        discovery.test_frameworks = sorted(discovery.test_frameworks)
        discovery.entry_points = sorted(entry_points)
        discovery.config_files = config_files
        discovery.documentation = documentation
        discovery.source_dirs = source_dirs
        discovery.test_dirs = test_dirs
        discovery.dependency_manifests = dep_manifests
        discovery.git_available = os.path.isdir(os.path.join(root, ".git"))

        # Project type heuristics.
        if "python" in languages and "typescript" in languages:
            discovery.project_type = ProjectType.MIXED
        elif "typescript" in languages:
            discovery.project_type = ProjectType.TYPESCRIPT_APPLICATION
        elif "javascript" in languages:
            discovery.project_type = ProjectType.JAVASCRIPT_APPLICATION
        elif "python" in languages:
            discovery.project_type = (
                ProjectType.PYTHON_APPLICATION
                if entry_points or os.path.exists(setup_py)
                else ProjectType.PYTHON_LIBRARY
            )
        elif config_files and not languages:
            discovery.project_type = ProjectType.CONFIG_ONLY

        return discovery

    @staticmethod
    def _extract_json_keys(content: str, keys: tuple[str, ...]) -> list[str]:
        found: list[str] = []
        for key in keys:
            for m in re.finditer(re.escape(key) + r"\s*:\s*\{([^}]*)\}", content, re.S):
                for dep in re.finditer(r'"([^"]+)"', m.group(1)):
                    found.append(dep.group(1))
        return found

    @staticmethod
    def _list_files(directory: str, limit: int = 20) -> list[str]:
        found: list[str] = []
        try:
            for name in os.listdir(directory):
                full = os.path.join(directory, name)
                if os.path.isfile(full):
                    found.append(full)
                    if len(found) >= limit:
                        break
        except OSError:
            pass
        return found

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def analyze_file(self, file_path: str) -> FileAnalysis:
        """Analyze a single file, respecting safety bounds."""
        if not self.safety.is_within_root(file_path):
            return FileAnalysis(
                file_path=file_path,
                language="text",
                size_bytes=0,
                content_hash="",
                skipped=True,
                skip_reason="outside_repository_root",
                analyzed_at=_now(),
            )
        if self.safety.is_secret(file_path):
            return FileAnalysis(
                file_path=file_path,
                language="text",
                size_bytes=0,
                content_hash="",
                skipped=True,
                skip_reason="secret_file",
                analyzed_at=_now(),
            )
        if self.safety.is_binary(file_path):
            return FileAnalysis(
                file_path=file_path,
                language="binary",
                size_bytes=0,
                content_hash="",
                binary=True,
                skip_reason="binary_file",
                analyzed_at=_now(),
            )
        if self.safety.is_oversized(file_path):
            return FileAnalysis(
                file_path=file_path,
                language="text",
                size_bytes=0,
                content_hash="",
                skipped=True,
                skip_reason="oversized_file",
                analyzed_at=_now(),
            )

        language = detect_language(file_path)
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as f:
                source = f.read()
        except OSError as exc:
            return FileAnalysis(
                file_path=file_path,
                language=language,
                size_bytes=0,
                content_hash="",
                skipped=True,
                skip_reason=f"read error: {exc}",
                analyzed_at=_now(),
            )

        if language == "python":
            return self.python_analyzer.analyze(file_path, source)
        if language in ("javascript", "typescript"):
            return self.jsts_analyzer.analyze(file_path, source, language)
        return self.text_analyzer.analyze(file_path, source, language)

    def scan(self, discovery: RepositoryDiscovery) -> dict[str, FileAnalysis]:
        """Scan and analyze all analyzable files in the repository."""
        analyses: dict[str, FileAnalysis] = {}
        analyzed = 0
        skipped = 0
        count = 0

        for dirpath, dirnames, filenames in os.walk(self.repository_root):
            # Prune excluded directories in-place.
            dirnames[:] = [
                d
                for d in dirnames
                if not self.safety.is_excluded(os.path.join(dirpath, d))
            ]
            for name in filenames:
                if count >= self.max_files:
                    break
                count += 1
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, self.repository_root)
                if self.safety.is_excluded(full):
                    skipped += 1
                    continue
                result = self.analyze_file(full)
                if result.skipped:
                    skipped += 1
                else:
                    analyzed += 1
                analyses[full] = result
                analyses[rel] = result  # index by both absolute and relative
            if count >= self.max_files:
                break

        discovery.file_count = count
        discovery.analyzed_file_count = analyzed
        discovery.skipped_file_count = skipped

        # Build dependency edges from file imports.
        symbol_index = {
            s.file_path: s.symbol_id
            for fa in analyses.values()
            for s in fa.symbols
            if s.symbol_type == SymbolType.MODULE
        }
        for fa in analyses.values():
            if fa.imports:
                self.dependency_analyzer.add_file_imports(
                    fa.file_path, fa.imports, symbol_index
                )

        return analyses

    def build_map(
        self, discovery: RepositoryDiscovery, analyses: dict[str, FileAnalysis]
    ) -> RepositoryMap:
        dependencies = self.dependency_analyzer.dependencies
        return build_repository_map(discovery, analyses, dependencies)

