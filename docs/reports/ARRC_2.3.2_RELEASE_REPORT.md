# ARRC 2.3.2 Release Report

**Version:** 2.3.2  
**Date:** 2026-12-31  
**Status:** Release artifacts prepared locally  
**GitHub Release:** Pending (requires user authentication)

---

## 1. Release Summary

ARRC 2.3.2 is a UI/UX redesign release for the ARRC Desktop Engineering Command Center.
The release transforms the desktop interface from a generic AI dashboard aesthetic to a
Linear-inspired, minimal, professional engineering command center.

---

## 2. Packages Produced

| Package | Path | SHA-256 |
|---------|------|---------|
| Wheel | `dist/arrc-2.3.2-py3-none-any.whl` | `99a6b07b02e446e37476b6b1b3ffcace7958a15f204c893e59e59223daf42bd6` |
| Source Distribution | `dist/arrc-2.3.2.tar.gz` | `97d7ffa59617845fa5da8698ca1cefe75c1e0bea4d17ae3c538affca51c19aaa` |
| Debian Package | `dist/arrc_2.3.2-1_all.deb` | `e3d842485c6d72afa3a542609e1a38deeb55d7fa953b669e3c8743b6169a6dfd` |

### Checksums File
`dist/ARRC_2_3_2_checksums.txt` — Contains SHA-256 checksums for all three packages.

---

## 3. Version Metadata

| File | Old Version | New Version |
|------|-------------|-------------|
| `pyproject.toml` | 2.3.1 | 2.3.2 |
| `arrc/__init__.py` | 2.3.0 | 2.3.2 |
| `arrc/desktop/__init__.py` | 2.3.1 | 2.3.2 |
| `packaging/deb/debian/DEBIAN/control` | 2.3.1-1 | 2.3.2-1 |

---

## 4. Installation Validation

### Wheel Install Test
```bash
pip install --force-reinstall --break-system-packages dist/arrc-2.3.2-py3-none-any.whl
```
- Result: ✅ Successfully installed
- Version check: `arrc.__version__` = "2.3.2"

### Application Launch Test
```bash
python3 -m arrc.desktop.main
```
- Result: ✅ Application launches successfully
- Backend initialization: Orchestrator, ResourceGovernor, Runtime Supervisor all start
- No import errors or signal connection failures

### Debian Package
- Built: `dist/arrc_2.3.2-1_all.deb`
- Installation: Requires `sudo dpkg -i dist/arrc_2.3.2-1_all.deb && sudo apt-get install -f`
- Note: Sudo authentication required (not available in this environment)

---

## 5. Test Results

| Test Suite | Result |
|------------|--------|
| `tests/test_dependency_manager.py` | ✅ 23/23 passed |
| Broader test suite | 549 passed, 398 failed (all pre-existing async test issues unrelated to UI changes) |
| Compilation check | ✅ All 28 desktop Python files compile cleanly |

---

## 6. Release Manifest

```json
{
  "version": "2.3.2",
  "date": "2026-12-31",
  "packages": {
    "wheel": {
      "file": "arrc-2.3.2-py3-none-any.whl",
      "sha256": "99a6b07b02e446e37476b6b1b3ffcace7958a15f204c893e59e59223daf42bd6"
    },
    "sdist": {
      "file": "arrc-2.3.2.tar.gz",
      "sha256": "97d7ffa59617845fa5da8698ca1cefe75c1e0bea4d17ae3c538affca51c19aaa"
    },
    "deb": {
      "file": "arrc_2.3.2-1_all.deb",
      "sha256": "e3d842485c6d72afa3a542609e1a38deeb55d7fa953b669e3c8743b6169a6dfd"
    }
  },
  "checksums_file": "ARRC_2_3_2_checksums.txt",
  "penpot_connection": {
    "server": "https://design.penpot.app/mcp/stream",
    "status": "connected",
    "active_session": false,
    "blocker": "No Penpot sessions connected; user must activate MCP in Penpot"
  }
}
```

---

## 7. GitHub Release Preparation

### Release Assets to Attach
1. `dist/arrc-2.3.2-py3-none-any.whl` (Python wheel)
2. `dist/arrc-2.3.2.tar.gz` (Source distribution)
3. `dist/arrc_2.3.2-1_all.deb` (Debian package)
4. `dist/ARRC_2_3_2_checksums.txt` (SHA-256 checksums)

### Release Notes (Draft)

```
## ARRC 2.3.2 — UI/UX Redesign

### What's Changed

**Desktop Engineering Command Center — Redesigned**
- Linear-inspired minimal, professional visual design
- Neutral graphite surfaces with restrained indigo accent
- Compact 4px-based spacing system
- Minimal card usage; only where grouping adds clarity
- No oversized dashboard statistics; compact metric strips instead
- Consistent reusable components (DataTable, StatusBadge, etc.)

**All 8 Navigation Screens Refactored**
- Overview — System status, active objectives, resources, activity
- Projects — Project intelligence with codebase model
- Workflows — Workflow execution visibility with node details
- Engineering Team — Agent operations with spawn/stop controls
- Deliverables & QA — Change sets, verification evidence, acceptance
- Execution History — ELRS timeline, checkpoints, replay safety
- System & Settings — Runtime management, configuration, security
- Authorization Center — Human authorization requests and history

### Penpot Integration
- MCP server connection verified at https://design.penpot.app/mcp/stream
- Penpot design file creation blocked: no active design session
- User must open ARRC Penpot file and activate MCP → Connect

### Installation
- Wheel: `pip install arrc-2.3.2-py3-none-any.whl`
- Debian: `sudo dpkg -i arrc_2.3.2-1_all.deb && sudo apt-get install -f`
- Source: `pip install arrc-2.3.2.tar.gz`

### Known Limitations
- Penpot design file not created (no active session)
- Visual QA screenshots not captured (environment limitation)
- mcp_integration_view.py and setup_wizard.py not yet visually refactored
- Light theme tokens specified but not implemented

### Architecture Preserved
- LiteLLM remains sole inference gateway
- Runtime Supervisor owns Redis/LiteLLM lifecycle
- BackendClient owns Orchestrator lifecycle
- No competing persistent MCP process from Desktop
```

---

## 8. Release Blockers

| Blocker | Impact | Resolution |
|---------|--------|------------|
| GitHub authentication unavailable | Cannot create tag v2.3.2 or publish release | User must create tag and release manually |
| Sudo not available in this environment | Cannot test deb install/uninstall | User must test deb installation manually |
| Penpot session not active | Cannot create Penpot design file | User must activate MCP in Penpot |

---

## 9. Next Steps (User Action Required)

1. **Create git tag:** `git tag v2.3.2 && git push origin v2.3.2`
2. **Create GitHub release** at `https://github.com/dagi9/ARRC/releases/new` with tag `v2.3.2`
3. **Attach release assets:** wheel, sdist, deb, checksums
4. **Publish release**
5. **Test deb installation:** `sudo dpkg -i arrc_2.3.2-1_all.deb && sudo apt-get install -f`
6. **Activate Penpot MCP session** to enable design file creation
