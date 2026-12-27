"""Web & File Intelligence Hub (URL Summarizer, Doc Reader, Organizer, Reports)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel
from rynis.modules.web_research.reader import fetch_webpage_text, save_research_note


class WebAndFileHubView(QWidget):
    """Combined Web Research & File Intelligence center (safety-gated)."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._last_web_title = ""
        self._last_web_url = ""
        self._pending_moves: list[tuple[Path, Path]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        title = QLabel("WEB && FILE INTELLIGENCE")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        root.addWidget(title)

        tabs = QTabWidget()
        tabs.addTab(self._build_web_tab(), "Web Reader && Research Notes")
        tabs.addTab(self._build_file_tab(), "File Intelligence && Organizer")
        root.addWidget(tabs, stretch=1)

    def _build_web_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        panel = GlassPanel(title="Summarize Webpage (SSRF-Protected)", badge="PUBLIC HTTP/S", badge_color="#38BDF8")
        row = QHBoxLayout()
        self._url_input = QLineEdit()
        self._url_input.setPlaceholderText("https://example.com/article")
        row.addWidget(self._url_input, stretch=1)

        fetch_btn = QPushButton("Fetch && Summarize")
        fetch_btn.setProperty("accent", True)
        fetch_btn.clicked.connect(self._on_fetch_web)
        row.addWidget(fetch_btn)

        save_btn = QPushButton("Save Research Note")
        save_btn.clicked.connect(self._on_save_web_note)
        row.addWidget(save_btn)
        panel.add_layout(row)

        self._web_status = QLabel("Fetches public webpages only — local/private IPs are blocked.")
        self._web_status.setObjectName("MutedLabel")
        self._web_status.setWordWrap(True)
        panel.add_widget(self._web_status)

        self._web_output = QTextEdit()
        self._web_output.setReadOnly(True)
        panel.add_widget(self._web_output, stretch=1)
        layout.addWidget(panel, stretch=1)
        return page

    def _build_file_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        doc_panel = GlassPanel(title="Document Reader & Summarizer", badge="APPROVED ROOTS", badge_color="#34D399")
        r1 = QHBoxLayout()
        self._file_path = QLineEdit()
        self._file_path.setPlaceholderText("Choose a document inside Documents, Downloads, Desktop, or data/...")
        r1.addWidget(self._file_path, stretch=1)

        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._on_browse_doc)
        r1.addWidget(browse_btn)

        read_btn = QPushButton("Read")
        read_btn.clicked.connect(self._on_read_doc)
        r1.addWidget(read_btn)

        sum_btn = QPushButton("Summarize")
        sum_btn.setProperty("accent", True)
        sum_btn.clicked.connect(self._on_summarize_doc)
        r1.addWidget(sum_btn)

        rep_btn = QPushButton("Save Report")
        rep_btn.clicked.connect(self._on_save_report)
        r1.addWidget(rep_btn)
        doc_panel.add_layout(r1)

        self._doc_output = QTextEdit()
        self._doc_output.setPlaceholderText("Document text or AI summary will appear here...")
        doc_panel.add_widget(self._doc_output, stretch=1)
        layout.addWidget(doc_panel, stretch=2)

        org_panel = GlassPanel(title="Safe Folder Organizer (Preview Before Move)", badge="APPROVAL GATE", badge_color="#FBBF24")
        r2 = QHBoxLayout()
        self._org_folder = QLineEdit("downloads")
        r2.addWidget(self._org_folder, stretch=1)

        prev_btn = QPushButton("Preview Organize")
        prev_btn.clicked.connect(self._on_preview_organize)
        r2.addWidget(prev_btn)

        self._apply_org_btn = QPushButton("Approve && Move")
        self._apply_org_btn.setEnabled(False)
        self._apply_org_btn.clicked.connect(self._on_apply_organize)
        r2.addWidget(self._apply_org_btn)
        org_panel.add_layout(r2)

        self._org_status = QLabel("Groups top-level files into Documents, Images, Archives, Code, etc. Never overwrites.")
        self._org_status.setObjectName("MutedLabel")
        self._org_status.setWordWrap(True)
        org_panel.add_widget(self._org_status)
        layout.addWidget(org_panel, stretch=1)
        return page

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------
    def _on_fetch_web(self) -> None:
        url = self._url_input.text().strip()
        if not url:
            return
        ok, title, text, err = fetch_webpage_text(url)
        if not ok:
            self._web_status.setText(err)
            return
        self._last_web_title = title
        self._last_web_url = url
        sum_ok, summary = self._controller.backend.ai_brain.summarize_text(title, text)
        self._web_status.setText(f"Fetched '{title}' ({len(text)} chars). AI Summary: {'ready' if sum_ok else 'key missing'}.")
        self._web_output.setPlainText(summary if sum_ok else text[:4000])

    def _on_save_web_note(self) -> None:
        content = self._web_output.toPlainText().strip()
        if not content:
            return
        ok, msg, _path = save_research_note(
            self._controller.backend.data_dir / "research",
            self._last_web_title or "research_note",
            self._last_web_url or self._url_input.text().strip(),
            content,
        )
        self._web_status.setText(msg)

    def _on_browse_doc(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Document",
            str(Path.home() / "Documents"),
            "Documents (*.txt *.md *.pdf *.csv *.json *.log *.py *.yaml)",
        )
        if path:
            self._file_path.setText(path)

    def _on_read_doc(self) -> None:
        ok, content, msg = self._controller.backend.file_intel.read_document(self._file_path.text().strip())
        self._doc_output.setPlainText(content if ok else msg)

    def _on_summarize_doc(self) -> None:
        ok, content, msg = self._controller.backend.file_intel.read_document(self._file_path.text().strip())
        if not ok:
            self._doc_output.setPlainText(msg)
            return
        _sok, summary = self._controller.backend.ai_brain.summarize_text(
            Path(self._file_path.text().strip()).name,
            content,
        )
        self._doc_output.setPlainText(summary)

    def _on_save_report(self) -> None:
        content = self._doc_output.toPlainText().strip()
        if not content:
            return
        ok, msg, _p = self._controller.backend.file_intel.save_report(
            "documents",
            "rynis_document_report.md",
            content,
            overwrite=False,
        )
        if not ok and "already exists" in msg.lower():
            reply = QMessageBox.warning(
                self,
                "Overwrite Report?",
                f"{msg}\n\nOverwrite this existing report?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply == QMessageBox.StandardButton.Yes:
                ok, msg, _p = self._controller.backend.file_intel.save_report(
                    "documents",
                    "rynis_document_report.md",
                    content,
                    overwrite=True,
                )
        QMessageBox.information(self, "Save Report", msg)

    def _on_preview_organize(self) -> None:
        ok, moves, msg = self._controller.backend.file_intel.preview_organize_folder(self._org_folder.text().strip())
        self._pending_moves = moves if ok else []
        self._apply_org_btn.setEnabled(bool(self._pending_moves))
        preview_lines = [msg] + [f"• {s.name} → {d.parent.name}/{d.name}" for s, d in self._pending_moves[:10]]
        self._org_status.setText("\n".join(preview_lines))

    def _on_apply_organize(self) -> None:
        if not self._pending_moves:
            return
        reply = QMessageBox.question(
            self,
            "Approve Folder Organization",
            f"Move {len(self._pending_moves)} file(s) into categorized subfolders? Existing files will never be overwritten.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        _ok, msg, _moved = self._controller.backend.file_intel.apply_organize_moves(
            self._pending_moves,
            confirmed=True,
        )
        self._pending_moves = []
        self._apply_org_btn.setEnabled(False)
        self._org_status.setText(msg)
