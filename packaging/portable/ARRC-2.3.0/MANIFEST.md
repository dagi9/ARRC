# ARRC 2.3.0 Release Manifest

Generated: 2026-12-30 20:30:00 UTC
Version: 2.3.0
Git Commit: $(git rev-parse HEAD 2>/dev/null || echo "unknown")

## Release Artifacts

| Artifact | Format | Size | SHA-256 |
|----------|--------|------|---------|
| arrc-2.3.0-py3-none-any.whl | Python Wheel | 773113 bytes | 7c17306f3c7c8238bf4433c4129e5d6b1549338b4fd09bf810c4d085c1bb8c47 |
| arrc-2.3.0.tar.gz | Source Distribution | 878006 bytes | 596743d16eeabb8ed02671afd669094a3644f3b1dff0a2e80c7493b7c855c42b |
| arrc_2.3.0-1_all.deb | Debian Package | 1341128 bytes | 11f6fdbb8cbf8cdeb282c82873068d17d84b89a36fba7f1af4bee708982a16a8 |
| ARRC-2.3.0-linux-x86_64.tar.gz | Portable Archive | 2112406 bytes | 980d1967ec21ab8c4b1bfdfbeeedc7a2def6deeaa9bffbd6490ceb0031ea5a6a |

## Artifact Details

### Python Wheel (arrc-2.3.0-py3-none-any.whl)
- Format: Pure Python wheel (py3-none-any)
- Files: 246
- Entry Points: arrc, arrc-desktop, arrc-mcp
- Python Requirement: >=3.10
- Dependencies: PyYAML>=6.0,<7.0; PySide6>=6.0,<7.0 (extra: desktop); pytest>=8.0 (extra: dev)

### Source Distribution (arrc-2.3.0.tar.gz)
- Files: 275
- Includes: Source code, documentation, tests, configuration templates
- License: Apache-2.0

### Debian Package (arrc_2.3.0-1_all.deb)
- Architecture: all
- Installed Size: 51200 KB
- Dependencies: python3 (>=3.10), python3-yaml (>=6.0), python3-psutil, python3-pyside6 (>=6.0), python3-redis, python3-pyyaml, python3-psutil, redis-server, python3-pip
- Recommends: python3-pyside6 (>=6.0), redis-server, python3-pip, curl
- Suggests: git, python3-venv, python3-dev
- Installs to: /usr/lib/python3/dist-packages/arrc/, /usr/bin/, /usr/share/applications/, /usr/share/icons/, /usr/share/doc/arrc/

### Portable Archive (ARRC-2.3.0-linux-x86_64.tar.gz)
- Contents: Wheel, Debian package, Source distribution, Documentation, Desktop entry, Icon
- Self-contained distribution for offline installation

## Entry Points

| Command | Module | Description |
|---------|--------|-------------|
| arrc | arrc.__main__:main | Show usage and available commands |
| arrc-desktop | arrc.desktop.main:main | Launch Desktop Engineering Command Center |
| arrc-mcp | arrc.mcp.stdio_server:main | Start MCP server for Kilo integration |

## Installation Methods

### From Wheel (Recommended)
```bash
pip install arrc-2.3.0-py3-none-any.whl
# With Desktop dependencies:
pip install arrc-2.3.0-py3-none-any.whl[desktop]
```

### From Source Distribution
```bash
pip install arrc-2.3.0.tar.gz
```

### Debian/Ubuntu/Mint
```bash
sudo dpkg -i arrc_2.3.0-1_all.deb
sudo apt-get install -f  # Install dependencies if needed
```

### Portable Archive
```bash
tar -xzf ARRC-2.3.0-linux-x86_64.tar.gz
cd ARRC-2.3.0
# Use wheel or deb as needed
```

## System Requirements

- **OS**: Linux (Debian/Ubuntu/Mint tested)
- **Python**: >=3.10
- **RAM**: ~8 GB recommended
- **Storage**: ~500 MB for installation
- **Runtime Dependencies**: Redis, LiteLLM (external)

## Verification

All artifacts verified:
- SHA-256 checksums match
- All 406 tests pass (389 regression + 17 E2E)
- Desktop application launches successfully
- MCP server starts and registers modules
- CLI entry points functional: arrc, arrc-desktop, arrc-mcp

## Known Limitations

1. AppImage not available (appimagetool not available in build environment)
2. Live-provider validation pending (LiteLLM/NVIDIA NIM not available in test environment)
3. Performance baselines unmeasured (require production workload)
3. NVIDIA NIM/LiteLLM multi-turn tool-loop issue unverified

## Support

- Repository: https://github.com/dagi9/ARRC
- Issues: https://github.com/dagi9/ARRC/issues
- License: Apache-2.0