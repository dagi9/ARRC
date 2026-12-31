"""Projects — Project management and PIS intelligence view."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.kilo_sessions import list_kilo_sessions
from arrc.desktop.runtime.project_service import (
    ProjectService,
    _repo_name_from_url,
    default_projects_root,
)
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.components.data_table import DataTable


class _ProjectDialog(QDialog):
    """Create or clone a project."""

    def __init__(self, mode: str = "new", repos: Optional[list[dict[str, str]]] = None, parent=None) -> None:
        super().__init__(parent)
        self.mode = mode
        self.setWindowTitle("New Project" if mode == "new" else "Clone GitHub Repository")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.repo_combo = QComboBox(self)
        if mode == "clone" and repos:
            self.repo_combo.addItem("Choose a repository from your GitHub…", "")
            for repo in repos:
                label = repo.get("name", "")
                if repo.get("description"):
                    label += f" — {repo['description']}"
                self.repo_combo.addItem(label, repo.get("url", ""))
            form.addRow("My repositories:", self.repo_combo)

        self.name_input = QLineEdit(self)
        self.path_input = QLineEdit(self)
        self.path_input.setPlaceholderText(str(default_projects_root() / "my-project"))
        self.url_input = QLineEdit(self)
        self.url_input.setPlaceholderText("https://github.com/user/repo.git")
        self.init_git = QCheckBox("Initialize a git repository", self)
        self.init_git.setChecked(True)

        form.addRow("Project name:", self.name_input)
        form.addRow("Local path:", self.path_input)
        if mode == "clone":
            form.addRow("GitHub URL:", self.url_input)
        else:
            form.addRow("", self.init_git)
        layout.addLayout(form)

        browse = QPushButton("Browse for existing source folder…")
        browse.setObjectName("secondary_btn")
        browse.clicked.connect(self._browse_folder)
        layout.addWidget(browse)

        self.error_label = QLabel("", self)
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if mode == "clone":
            self.repo_combo.currentIndexChanged.connect(self._on_repo_selected)
            self.url_input.textChanged.connect(self._on_url_changed)
            hint = QLabel(
                "You can point to an existing extracted source folder; "
                "files will never be overwritten or deleted."
            )
            hint.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            hint.setWordWrap(True)
            layout.addWidget(hint)
        else:
            self.name_input.textChanged.connect(self._on_name_changed)

    def _on_name_changed(self, name: str) -> None:
        clean = name.strip()
        if clean and not self.path_input.text().strip():
            self.path_input.setText(str(default_projects_root() / clean))

    def _browse_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Source Folder")
        if folder:
            self.path_input.setText(folder)

    def _on_repo_selected(self, _index: int) -> None:
        url = self.repo_combo.currentData() or ""
        if url:
            self.url_input.setText(url)

    def _on_url_changed(self, url: str) -> None:
        if not url.strip():
            return
        repo_name = _repo_name_from_url(url)
        if not self.name_input.text().strip():
            self.name_input.setText(repo_name)
        if not self.path_input.text().strip():
            self.path_input.setText(str(default_projects_root() / repo_name))

    def values(self) -> dict[str, Any]:
        return {
            "name": self.name_input.text().strip(),
            "path": self.path_input.text().strip(),
            "url": self.url_input.text().strip(),
            "init_git": self.init_git.isChecked(),
        }

    def validate(self) -> bool:
        values = self.values()
        if self.mode == "clone" and not values["url"]:
            self.error_label.setText("GitHub URL is required.")
            self.error_label.show()
            return False
        if not values["path"]:
            self.error_label.setText("Local path is required.")
            self.error_label.show()
            return False
        return True

    def accept(self) -> None:  # noqa: D401
        if self.validate():
            super().accept()


class ProjectsView(QWidget):
    """Project management interface view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.projects = ProjectService()
        self._selected_project_id: Optional[str] = None
        self._agents: list[dict[str, Any]] = []

        self._setup_ui()
        self._connect_signals()
        self._start_refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        header = QHBoxLayout()
        title = QLabel("Projects")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        subtitle = QLabel("Project management, PIS intelligence, and Kilo sessions")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()

        self._new_btn = QPushButton("New Project")
        self._new_btn.setObjectName("primary_btn")
        self._new_btn.clicked.connect(self._on_new_project)
        header.addWidget(self._new_btn)

        self._open_btn = QPushButton("Open Folder")
        self._open_btn.setObjectName("secondary_btn")
        self._open_btn.clicked.connect(self._on_open_folder)
        header.addWidget(self._open_btn)

        self._clone_btn = QPushButton("Clone GitHub Repo")
        self._clone_btn.setObjectName("secondary_btn")
        self._clone_btn.clicked.connect(self._on_clone_github)
        header.addWidget(self._clone_btn)

        self._link_btn = QPushButton("Link Kilo Session")
        self._link_btn.setObjectName("secondary_btn")
        self._link_btn.clicked.connect(self._on_link_kilo_session)
        header.addWidget(self._link_btn)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setObjectName("secondary_btn")
        self._refresh_btn.clicked.connect(self._refresh_data)
        header.addWidget(self._refresh_btn)

        layout.addLayout(header)
        layout.addWidget(subtitle)

        self._status_label = QLabel("")
        self._status_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._status_label)

        # Agents summary
        self._agents_summary = QLabel("Agents: 0 running · 0 waiting · 0 failed")
        self._agents_summary.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        layout.addWidget(self._agents_summary)

        # Projects list
        projects_card = QFrame()
        projects_card.setObjectName("projects_card")
        projects_card.setStyleSheet(
            f"""
            QFrame#projects_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        p_layout = QVBoxLayout(projects_card)
        p_layout.setContentsMargins(16, 14, 16, 14)
        p_layout.setSpacing(SPACE_MD_PX)

        self._projects_table = DataTable(
            columns=["ID", "Name", "Source", "Path", "Language", "Last Indexed", "Status"],
            row_height=36,
        )
        self._projects_table.itemSelectionChanged.connect(self._on_projects_table_selection)
        p_layout.addWidget(self._projects_table)
        layout.addWidget(projects_card)

        # Details
        detail_card = QFrame()
        detail_card.setObjectName("project_detail_card")
        detail_card.setStyleSheet(
            f"""
            QFrame#project_detail_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(SPACE_MD_PX)

        detail_title = QLabel("Project Details")
        detail_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        detail_layout.addWidget(detail_title)

        self._detail_content = QVBoxLayout()
        self._detail_content.setSpacing(SPACE_MD_PX)
        detail_layout.addLayout(self._detail_content)
        detail_layout.addStretch()

        self._detail_empty = QLabel("Select a project to inspect its details.")
        self._detail_empty.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self._detail_content.addWidget(self._detail_empty)

        layout.addWidget(detail_card)

    # ------------------------------------------------------------------
    # Signals and refresh
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.agents_loaded.connect(self._on_agents_loaded)

    def _start_refresh(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    @Slot(list)
    def _on_agents_loaded(self, agents: list) -> None:
        self._agents = list(agents or [])
        running = sum(
            1
            for a in self._agents
            if str(a.get("status", "")).lower() in ("running", "active", "working")
        )
        waiting = sum(
            1
            for a in self._agents
            if str(a.get("status", "")).lower() in ("idle", "waiting", "pending", "queued")
        )
        failed = sum(
            1
            for a in self._agents
            if str(a.get("status", "")).lower() in ("failed", "error", "cancelled")
        )
        self._agents_summary.setText(
            f"Agents: {len(self._agents)} total · {running} running · {waiting} waiting · {failed} failed"
        )

    def _refresh_data(self) -> None:
        try:
            projects = self.projects.list_projects()
            rows = []
            for p in projects:
                rows.append(
                    [
                        str(p.get("project_id", ""))[:8] + "...",
                        str(p.get("name", "unknown")),
                        str(p.get("source", "local")),
                        str(p.get("path", "")),
                        str(p.get("language", "unknown")),
                        str(p.get("last_indexed", ""))[:19],
                        str(p.get("status", "unknown")),
                    ]
                )
            self._projects_table.set_rows(rows)
            self._status_label.setText(
                f"{len(projects)} project(s)" if projects else
                "No projects yet — create a project or import a GitHub/Kilo session."
            )
            if self._selected_project_id:
                project = self.projects.get_project(self._selected_project_id)
                if project:
                    self._show_project_detail(project)
        except Exception as exc:  # noqa: BLE001
            self._status_label.setText(f"Failed to load projects: {exc}")

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_new_project(self) -> None:
        dialog = _ProjectDialog("new", parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            project = self.projects.create_local_project(
                values["name"], values["path"], values["init_git"]
            )
            self._selected_project_id = project["project_id"]
            self._refresh_data()
            self._status_label.setText(f"Created project: {project.get('name', '')}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Project Creation Failed", str(exc))

    def _on_open_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Open Project Folder")
        if not folder:
            return
        try:
            project = self.projects.create_local_project("", folder)
            self._selected_project_id = project["project_id"]
            self._refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Open Project Failed", str(exc))

    def _on_clone_github(self) -> None:
        repos = self.projects.list_github_repos()
        dialog = _ProjectDialog("clone", repos=repos, parent=self)
        if repos:
            dialog.repo_combo.setCurrentIndex(0)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            self._status_label.setText("Cloning repository...")
            project = self.projects.clone_github_project(
                values["url"], values["path"], values["name"] or None
            )
            self._selected_project_id = project["project_id"]
            self._refresh_data()
            self._status_label.setText(f"Cloned project: {project.get('name', '')}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Clone Failed", str(exc))
            self._status_label.setText("")

    def _on_link_kilo_session(self) -> None:
        sessions = list_kilo_sessions()
        if not sessions:
            QMessageBox.information(
                self,
                "No Kilo Sessions",
                "No Kilo sessions with a workspace were found.",
            )
            return
        labels = [
            f"{s['title']} — {s['directory']} ({s['updated_at'][:16]})"
            for s in sessions
        ]
        choice, ok = QInputDialog.getItem(
            self,
            "Link Kilo Session",
            "Select a Kilo session:",
            labels,
            0,
            False,
        )
        if not ok:
            return
        session = sessions[labels.index(choice)]
        try:
            project = self.projects.register_kilo_session(session)
            self._selected_project_id = project["project_id"]
            self._refresh_data()
            self._status_label.setText(
                f"Linked Kilo session: {session.get('title', '')}"
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Link Session Failed", str(exc))

    def _on_projects_table_selection(self) -> None:
        selected = self._projects_table.selected_row_data()
        if not selected:
            return
        prefix = selected[0].rstrip(".")
        for project in self.projects.list_projects():
            if str(project["project_id"]).startswith(prefix):
                self._selected_project_id = project["project_id"]
                self._show_project_detail(project)
                break

    def _show_project_detail(self, project: dict) -> None:
        while self._detail_content.count():
            child = self._detail_content.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            sub = child.layout()
            if sub is not None:
                while sub.count():
                    sub_child = sub.takeAt(0)
                    w = sub_child.widget()
                    if w is not None:
                        w.setParent(None)
                        w.deleteLater()
                sub.deleteLater()

        rows = [
            ("Project ID", project.get("project_id", "")),
            ("Name", project.get("name", "")),
            ("Path", project.get("path", "")),
            ("Source", project.get("source", "local")),
            ("GitHub URL", project.get("repo_url", "") or "—"),
            ("Kilo Session", project.get("kilo_session_id", "") or "—"),
            ("Language", project.get("language", "unknown")),
            ("Last Indexed", str(project.get("last_indexed", ""))[:19] or "never"),
        ]
        for label_text, value in rows:
            row = QHBoxLayout()
            label = QLabel(f"{label_text}:")
            label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            label.setFixedWidth(110)
            val = QLabel(str(value))
            val.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
            val.setWordWrap(True)
            row.addWidget(label)
            row.addWidget(val, stretch=1)
            container = QWidget()
            container.setLayout(row)
            self._detail_content.addWidget(container)

        actions = QHBoxLayout()
        open_kilo = QPushButton("Open in Kilo")
        open_kilo.setObjectName("secondary_btn")
        open_kilo.clicked.connect(lambda: self._on_open_in_kilo())
        actions.addWidget(open_kilo)

        reindex = QPushButton("Re-index")
        reindex.setObjectName("secondary_btn")
        reindex.clicked.connect(self._on_reindex_project)
        actions.addWidget(reindex)

        remove = QPushButton("Unregister")
        remove.setObjectName("secondary_btn")
        remove.clicked.connect(self._on_unregister_project)
        actions.addWidget(remove)
        actions.addStretch()
        container = QWidget()
        container.setLayout(actions)
        self._detail_content.addWidget(container)

    def _on_open_in_kilo(self) -> None:
        if not self._selected_project_id:
            return
        if not self.projects.open_in_kilo(self._selected_project_id):
            QMessageBox.information(
                self, "Open in Kilo", "Kilo was not found or the workspace is unavailable."
            )

    def _on_reindex_project(self) -> None:
        if not self._selected_project_id:
            return
        try:
            self.projects.refresh_project(self._selected_project_id)
            self._refresh_data()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Re-index Failed", str(exc))

    def _on_unregister_project(self) -> None:
        if not self._selected_project_id:
            return
        reply = QMessageBox.question(
            self,
            "Unregister Project",
            "Remove this project from ARRC? Workspace files will not be deleted.",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.projects.unregister_project(self._selected_project_id)
        self._selected_project_id = None
        self._refresh_data()
