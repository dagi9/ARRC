# Desktop Performance and Accessibility

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2

## Target Hardware

- Intel Celeron N4120
- Approximately 8 GB RAM
- eMMC storage
- Linux Mint
- PySide6

## Performance Optimizations

| Area | Optimization |
|------|-------------|
| Refresh rate | 5-second polling interval (not continuous) |
| Event feed | Bounded to 100 items maximum |
| Data tables | Paginated, no unbounded row growth |
| Images/icons | None used (text-only interface) |
| Animations | None (static interface) |
| Background processes | None (single QApplication process) |
| Memory | No unbounded retention; data replaced on refresh |
| Database access | Through BackendClient only, no direct SQLite |
| UI thread | All backend calls are synchronous but fast; no expensive operations on UI thread |
| Layout | Minimal widget nesting, QStackedWidget for view switching |

## Refresh Strategy

- All views refresh on a 5-second timer
- Manual refresh available via TopBar refresh button
- Refresh disabled during active backend calls
- Connection loss shows error state, not frozen UI

## Accessibility

| Feature | Implementation |
|---------|---------------|
| Keyboard navigation | Standard Qt keyboard navigation (Tab, arrow keys) |
| Color independence | Status badges always include text labels |
| Contrast | WCAG AA compliant text on dark backgrounds |
| Font scaling | Uses system font sizes via Qt stylesheets |
| Screen reader | Standard Qt widget roles and labels |
| Focus indicators | Standard Qt focus rings |

## Text-Only Interface

The interface uses text labels and status badges exclusively — no icons, images, or decorative graphics. This ensures:
- Screen reader compatibility
- No image loading delays
- Consistent rendering across platforms
- Low memory usage

## Performance Testing

Tested by creating MainWindow with mock backend — all 8 views instantiate without error. Full application launch tested with offscreen Qt platform.

## Resource Usage

- Single QApplication process
- No background threads for UI updates
- BackendClient runs on main thread (fast synchronous calls)
- Runtime Supervisor uses background threads for service monitoring

## Files Created

- `docs/architecture/DESKTOP_PERFORMANCE_AND_ACCESSIBILITY.md` — This file

### Modified Files
- None
