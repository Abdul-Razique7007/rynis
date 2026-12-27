"""PC Intelligence Center view (live multi-drive, GPU, network, processes & health)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rynis.modules.desktop_ui.controllers.app_controller import AppController
from rynis.modules.desktop_ui.views.panels import LauncherPanel
from rynis.modules.desktop_ui.widgets.glass_panel import GlassPanel, StatusBadge
from rynis.modules.pc_intelligence.service import PCIntelligenceReport


def _clear_layout_widgets(layout) -> None:
    while layout.count() > 0:
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()


class PCIntelligenceView(QWidget):
    """Real Windows 11 PC Intelligence Center (lazy GPU & process refresh)."""

    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        title = QLabel("PC INTELLIGENCE CENTER")
        title.setStyleSheet("font-size: 18px; font-weight: 700; letter-spacing: 2px;")
        sub = QLabel(
            "Real-time CPU, RAM, multi-drive storage, optional GPU probe, network identity, "
            "running apps & process monitor."
        )
        sub.setObjectName("MutedLabel")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        hdr.addLayout(tbox, stretch=1)

        self._health_badge = StatusBadge("HEALTH --/100", "#34D399")
        hdr.addWidget(self._health_badge)

        refresh_btn = QPushButton("Refresh Telemetry")
        refresh_btn.setProperty("accent", True)
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self.refresh_report)
        hdr.addWidget(refresh_btn)

        brief_btn = QPushButton("Speak Summary")
        brief_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        brief_btn.clicked.connect(self._speak_summary)
        hdr.addWidget(brief_btn)
        root.addLayout(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        scroll.viewport().setStyleSheet("background: transparent;")
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(2, 2, 6, 8)
        body.setSpacing(12)

        # Top KPI row: CPU, RAM, GPU, Network
        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(10)
        self._cpu_lbl = QLabel("--%")
        self._cpu_lbl.setObjectName("MetricValue")
        self._ram_lbl = QLabel("--%")
        self._ram_lbl.setObjectName("MetricValue")
        self._ram_sub = QLabel("--")
        self._ram_sub.setObjectName("MutedLabel")
        self._gpu_lbl = QLabel("Probing...")
        self._gpu_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
        self._gpu_sub = QLabel("Graceful CPU mode if no NVIDIA GPU")
        self._gpu_sub.setObjectName("MutedLabel")
        self._gpu_sub.setWordWrap(True)
        self._net_lbl = QLabel("--")
        self._net_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
        self._net_sub = QLabel("--")
        self._net_sub.setObjectName("MutedLabel")

        kpi_grid.addWidget(self._card("CPU LOAD", self._cpu_lbl, QLabel("Windows GetSystemTimes")), 0, 0)
        kpi_grid.addWidget(self._card("MEMORY", self._ram_lbl, self._ram_sub), 0, 1)
        kpi_grid.addWidget(self._card("GPU", self._gpu_lbl, self._gpu_sub), 0, 2)
        kpi_grid.addWidget(self._card("NETWORK", self._net_lbl, self._net_sub), 0, 3)
        body.addLayout(kpi_grid)

        # Health advisories
        self._health_panel = GlassPanel(title="System Health Advisories", badge="LIVE", badge_color="#34D399")
        self._adv_lbl = QLabel("Click 'Refresh Telemetry' to scan system health.")
        self._adv_lbl.setWordWrap(True)
        self._health_panel.add_widget(self._adv_lbl)
        body.addWidget(self._health_panel)

        # Drives + Visible Apps row
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)

        drives_panel = GlassPanel(title="Storage Drives", badge="ALL DRIVES", badge_color="#38BDF8")
        self._drives_layout = QVBoxLayout()
        self._drives_layout.setSpacing(8)
        drives_panel.add_layout(self._drives_layout)
        mid_row.addWidget(drives_panel, stretch=1)

        apps_panel = GlassPanel(title="Running Applications", badge="VISIBLE WINDOWS", badge_color="#A78BFA")
        self._apps_lbl = QLabel("--")
        self._apps_lbl.setWordWrap(True)
        self._apps_lbl.setObjectName("MutedLabel")
        self._apps_lbl.setStyleSheet("font-size: 11.5px;")
        apps_panel.add_widget(self._apps_lbl)
        mid_row.addWidget(apps_panel, stretch=1)
        body.addLayout(mid_row)

        # Process monitor + Smart launcher
        bot_row = QHBoxLayout()
        bot_row.setSpacing(12)

        proc_panel = GlassPanel(title="Process Monitor", badge="TOP BY THREADS", badge_color="#22E6F5")
        self._proc_count_lbl = QLabel("0 processes")
        self._proc_count_lbl.setObjectName("MutedLabel")
        proc_panel.add_widget(self._proc_count_lbl)
        self._proc_list = QLabel("--")
        self._proc_list.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._proc_list.setStyleSheet("font-family: Consolas, monospace; font-size: 11px; color: #CBD5E1;")
        self._proc_list.setWordWrap(True)
        proc_panel.add_widget(self._proc_list)
        bot_row.addWidget(proc_panel, stretch=2)

        bot_row.addWidget(LauncherPanel(controller, columns=2), stretch=1)
        body.addLayout(bot_row)

        body.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, stretch=1)

        self._last_report: PCIntelligenceReport | None = None
        self.refresh_report()

    @staticmethod
    def _card(title: str, val: QLabel, sub: QLabel) -> QFrame:
        card = QFrame()
        card.setObjectName("SubCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(3)
        k = QLabel(title)
        k.setObjectName("MutedLabel")
        k.setStyleSheet("font-size: 10px; font-weight: 700; letter-spacing: 0.9px;")
        cl.addWidget(k)
        cl.addWidget(val)
        sub.setStyleSheet("font-size: 10.5px; color: #7A8CA8;")
        cl.addWidget(sub)
        return card

    def refresh_report(self) -> None:
        report = self._controller.get_pc_intelligence_report()
        self._last_report = report
        snap = report.snapshot

        self._health_badge.setText(f"HEALTH {report.health_score}/100")
        h_col = "#34D399" if report.health_score >= 80 else "#FBBF24" if report.health_score >= 55 else "#FB7185"
        self._health_badge.set_color(h_col)

        self._cpu_lbl.setText(f"{snap.cpu_percent:.0f}%" if snap.cpu_percent is not None else "N/A")
        self._ram_lbl.setText(f"{snap.memory_percent:.0f}%" if snap.memory_percent is not None else "N/A")
        if snap.memory_used_gb is not None and snap.memory_total_gb is not None:
            self._ram_sub.setText(f"{snap.memory_used_gb:.1f} / {snap.memory_total_gb:.1f} GB")

        gpu = report.gpu
        self._gpu_lbl.setText(gpu.name[:26])
        if gpu.available:
            self._gpu_sub.setText(
                f"{gpu.utilization_percent:.0f}% • {gpu.memory_used_mb:.0f}/{gpu.memory_total_mb:.0f} MB • {gpu.temperature_c:.0f}°C"
            )
        else:
            self._gpu_sub.setText(gpu.note or "CPU mode active")

        self._net_lbl.setText(report.network.status)
        self._net_sub.setText(f"{report.network.hostname} • {report.network.local_ip}")

        self._adv_lbl.setText("\n".join(f"• {a}" for a in report.advisories))

        _clear_layout_widgets(self._drives_layout)
        for drv in report.drives:
            row = QFrame()
            row.setObjectName("SubCard")
            rl = QVBoxLayout(row)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(3)
            top = QHBoxLayout()
            top.addWidget(QLabel(f"<b>{drv.mount}</b>"))
            top.addStretch(1)
            top.addWidget(QLabel(f"{drv.free_gb:.1f} GB free / {drv.total_gb:.1f} GB ({drv.used_percent:.0f}%)"))
            rl.addLayout(top)
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(drv.used_percent))
            bar.setTextVisible(False)
            bar.setFixedHeight(7)
            rl.addWidget(bar)
            self._drives_layout.addWidget(row)

        self._apps_lbl.setText(
            "\n".join(f"• {a}" for a in report.visible_apps) if report.visible_apps else "No visible app windows found."
        )
        self._proc_count_lbl.setText(f"{report.process_count} running process(es) (showing top 25 by threads)")
        lines = [f"{p.pid:>6}  {p.threads:>3}t  {p.name}" for p in report.top_processes]
        self._proc_list.setText("\n".join(lines) if lines else "Process enumeration unavailable.")

    def _speak_summary(self) -> None:
        if self._last_report is None:
            self.refresh_report()
        r = self._last_report
        if r is None:
            return
        cpu_txt = f"{r.snapshot.cpu_percent:.0f} percent" if r.snapshot.cpu_percent is not None else "unavailable"
        ram_txt = f"{r.snapshot.memory_percent:.0f} percent" if r.snapshot.memory_percent is not None else "unavailable"
        msg = (
            f"System health is {r.health_score} out of 100. "
            f"CPU load is {cpu_txt}, RAM usage is {ram_txt}. "
            f"{r.advisories[0] if r.advisories else ''}"
        )
        self._controller.speak_test_phrase(msg)
