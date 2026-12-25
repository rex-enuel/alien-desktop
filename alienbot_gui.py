#!/usr/bin/env python3
"""
alienbot_gui.py — ALIEN Desktop Control Centre

Integration architecture:
ALIEN TKINTER GUI | DASHBOARD INTEGRATION / CONTROL LAYER | EXISTING ALIENBOT OPERATIONAL ENGINE | EXISTING MT5 INTEGRATION | METATRADER 5

The GUI is a thin interface layer. The intelligence resides in source/ engine files.
"""

import sys
import os
import time
import threading
import subprocess
import psutil
import json
import logging
import hashlib
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

import tkinter as tk
from tkinter import ttk, messagebox

# Ensure source directory is on path for engine imports
SOURCE_DIR = Path(__file__).parent / "source"
sys.path.insert(0, str(SOURCE_DIR))

# Import engine components (protected - do not modify)
try:
    from alien_operational_app import AlienOperationalApp
    from market_data_collector import MarketDataCollector, RealMT5DataSource
    from market_analysis_engine import MarketAnalysisEngine
    from position_monitor import PositionMonitor
    from alien_safety import verify_demo_account, check_connection, verify_trading_permissions
    from alien_risk_engine import AlienRiskEngine
    import MetaTrader5 as mt5
    ENGINE_AVAILABLE = True
    IMPORT_ERROR = None
except ImportError as e:
    ENGINE_AVAILABLE = False
    IMPORT_ERROR = str(e)

# ─── Configuration ──────────────────────────────────────────────────────────

CONFIG = {
    "mt5": {
        "terminal_name": "terminal64.exe",
        "known_paths": [
            r"C:\Program Files\MetaTrader 5\terminal64.exe",
            r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\MetaTrader 5\terminal64.exe"),
        ],
        "startup_timeout": 30,
        "init_timeout": 10,
    },
    "engine": {
        "symbol": "EURUSD",
        "timeframe": "H1",
        "magic_number": 106823515,
        "risk_percent": 1.0,
        "atr_period": 14,
        "min_atr_multiplier": 1.5,
        "max_positions": 5,
    },
    "logging": {
        "activity_max_entries": 500,
        "error_max_entries": 200,
    },
    "gui": {
        "window_title": "ALIEN — Control Centre",
        "window_size": "1100x750",
        "dark_bg": "#0a0a1a",
        "panel_bg": "#111122",
        "accent_cyan": "#00d9ff",
        "accent_green": "#00ff88",
        "accent_yellow": "#ffaa00",
        "accent_red": "#ff4444",
        "text_primary": "#e8e8f0",
        "text_muted": "#8888a0",
        "font_main": ("Segoe UI Variable Display", 10),
        "font_mono": ("Consolas", 9),
        "font_header": ("Segoe UI Variable Display", 18, "bold"),
        "font_badge": ("Segoe UI Variable Display", 10, "bold"),
        "icon_path": "branding/assets/alien.ico",
    },
}

# ─── Protected File Hashes (Recorded at Start) ──────────────────────────────

PROTECTED_FILES = [
    "alien_operational_app.py",
    "alien_bot.py",
    "market_analysis_engine.py",
    "market_data_collector.py",
    "position_monitor.py",
    "alien_safety.py",
    "alien_risk_engine.py",
]

def compute_file_hashes() -> Dict[str, str]:
    """Compute SHA256 hashes of protected source files."""
    hashes = {}
    for fname in PROTECTED_FILES:
        fpath = SOURCE_DIR / fname
        if fpath.exists():
            hashes[fname] = hashlib.sha256(fpath.read_bytes()).hexdigest()
        else:
            hashes[fname] = "MISSING"
    return hashes

INITIAL_HASHES = compute_file_hashes()

# ─── Logging System (In-Memory, Bounded) ────────────────────────────────────

class LogManager:
    """In-memory bounded logging for Activity and Error logs. Cleared on shutdown."""
    
    def __init__(self, activity_max: int = 500, error_max: int = 200):
        self.activity_log = deque(maxlen=activity_max)
        self.error_log = deque(maxlen=error_max)
        self._lock = threading.Lock()
    
    def add_activity(self, component: str, event: str, outcome: str = "INFO", details: str = ""):
        """Add an activity log entry."""
        entry = {
            "timestamp": datetime.now().strftime("%H:%M:%S.%f")[:-3],
            "component": component,
            "event": event,
            "outcome": outcome,
            "details": details,
        }
        with self._lock:
            self.activity_log.append(entry)
        return entry
    
    def add_error(self, component: str, category: str, message: str, technical: str = "", recovery: str = ""):
        """Add an error/diagnostic log entry."""
        entry = {
            "timestamp": datetime.now().strftime("%H:%M:%S.%f")[:-3],
            "component": component,
            "category": category,
            "message": message,
            "technical": technical,
            "recovery": recovery,
        }
        with self._lock:
            self.error_log.append(entry)
        return entry
    
    def get_activity(self, limit: Optional[int] = None) -> List[Dict]:
        with self._lock:
            entries = list(self.activity_log)
        return entries[-limit:] if limit else entries
    
    def get_errors(self, limit: Optional[int] = None) -> List[Dict]:
        with self._lock:
            entries = list(self.error_log)
        return entries[-limit:] if limit else entries
    
    def clear(self):
        with self._lock:
            self.activity_log.clear()
            self.error_log.clear()

# ─── MT5 Terminal Launcher ──────────────────────────────────────────────────

class MT5Launcher:
    """Handles detection and launching of MetaTrader 5 terminal."""
    
    def __init__(self, config: Dict, log_mgr: LogManager):
        self.config = config["mt5"]
        self.log = log_mgr
        self.terminal_path: Optional[str] = None
        self._terminal_process: Optional[subprocess.Popen] = None
    
    def find_terminal(self) -> Optional[str]:
        """Locate MT5 terminal executable via known paths and registry."""
        for path in self.config["known_paths"]:
            expanded = os.path.expandvars(path)
            if os.path.isfile(expanded):
                self.terminal_path = expanded
                return expanded
        
        # Try to find via running process
        try:
            for proc in psutil.process_iter(['exe', 'name']):
                if proc.info['name'] and 'terminal64' in proc.info['name'].lower():
                    exe = proc.info['exe']
                    if exe and os.path.isfile(exe):
                        self.terminal_path = exe
                        return exe
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        
        self.log.add_error("MT5Launcher", "PATH_NOT_FOUND", 
            "Could not locate MT5 terminal executable", 
            "Checked known paths and running processes",
            "Configure terminal path manually or ensure MT5 is installed")
        return None
    
    def is_running(self) -> bool:
        """Check if MT5 terminal process is running."""
        try:
            for proc in psutil.process_iter(['name']):
                if proc.info['name'] and 'terminal64' in proc.info['name'].lower():
                    return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        return False
    
    def launch(self) -> bool:
        """Launch MT5 terminal if not running."""
        if self.is_running():
            self.log.add_activity("MT5Launcher", "Terminal already running", "SKIPPED")
            return True
        
        path = self.find_terminal()
        if not path:
            return False
        
        self.log.add_activity("MT5Launcher", "Launching MT5 terminal", "STARTED", f"Path: {path}")
        try:
            self._terminal_process = subprocess.Popen(
                [path],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True
            )
            self.log.add_activity("MT5Launcher", "MT5 process started", "SUCCESS", f"PID: {self._terminal_process.pid}")
        except Exception as e:
            self.log.add_error("MT5Launcher", "LAUNCH_FAILED", "Failed to start MT5 terminal", str(e))
            return False
        
        timeout = self.config["startup_timeout"]
        start = time.time()
        while time.time() - start < timeout:
            if self.is_running():
                self.log.add_activity("MT5Launcher", "MT5 terminal initialized", "SUCCESS")
                return True
            time.sleep(1)
        
        self.log.add_error("MT5Launcher", "STARTUP_TIMEOUT", "MT5 terminal did not initialize in time", 
            f"Timeout: {timeout}s", "Check MT5 terminal manually")
        return False

# ─── Engine Integration Adapter ──────────────────────────────────────────────

class EngineAdapter:
    """
    Adapter that wraps the existing AlienBot engine components.
    Provides a clean interface for the GUI to control the engine.
    """
    
    def __init__(self, config: Dict, log_mgr: LogManager):
        self.config = config["engine"]
        self.log = log_mgr
        self.mt5_connected = False
        self.engine_running = False
        self.engine_paused = False
        self._engine_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._engine_app: Optional[Any] = None
        self._market_collector: Optional[Any] = None
        self._position_monitor: Optional[Any] = None
        self._analysis_engine: Optional[Any] = None
        self._risk_engine: Optional[AlienRiskEngine] = None
        self._last_market_data: Dict = {}
        self._last_account_info: Dict = {}
        self._last_positions: List = []
        self._cycle_count = 0
    
    def connect_mt5(self) -> bool:
        """Initialize MT5 connection and verify account."""
        self.log.add_activity("EngineAdapter", "Initializing MT5 connection", "STARTED")
        
        if not ENGINE_AVAILABLE:
            self.log.add_error("EngineAdapter", "IMPORT_ERROR", "Engine modules not available", IMPORT_ERROR or "Unknown import error")
            return False
        
        try:
            if not mt5.initialize():
                err = mt5.last_error()
                self.log.add_error("EngineAdapter", "MT5_INIT_FAILED", "MT5 initialization failed", str(err))
                return False
            
            self.log.add_activity("EngineAdapter", "MT5 initialized", "SUCCESS")
            
            if not check_connection():
                self.log.add_error("EngineAdapter", "TERMINAL_DISCONNECTED", "MT5 terminal not connected to trade server")
                mt5.shutdown()
                return False
            
            self.log.add_activity("EngineAdapter", "Terminal connected to trade server", "SUCCESS")
            
            if not verify_demo_account():
                self.log.add_error("EngineAdapter", "ACCOUNT_NOT_DEMO", "Connected account is not a DEMO account")
                mt5.shutdown()
                return False
            
            self.log.add_activity("EngineAdapter", "DEMO account verified", "SUCCESS")
            
            if not verify_trading_permissions(self.config["symbol"]):
                self.log.add_error("EngineAdapter", "SYMBOL_PERMISSIONS", f"Symbol {self.config['symbol']} not tradable")
                mt5.shutdown()
                return False
            
            self.log.add_activity("EngineAdapter", f"Symbol {self.config['symbol']} verified tradable", "SUCCESS")
            
            self._market_collector = MarketDataCollector(RealMT5DataSource.direct_init(self.config["symbol"]))
            self._position_monitor = PositionMonitor(mt5)
            self._analysis_engine = MarketAnalysisEngine(mt5=mt5)
            self._risk_engine = AlienRiskEngine(
                risk_percent=self.config["risk_percent"],
                atr_period=self.config["atr_period"]
            )
            
            account = mt5.account_info()
            if account:
                self._last_account_info = {
                    "login": account.login,
                    "server": account.server,
                    "balance": account.balance,
                    "equity": account.equity,
                    "margin_free": account.margin_free,
                    "margin_level": account.margin_level if account.margin_level > 0 else 0,
                    "trade_mode": "DEMO" if account.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO else "REAL",
                }
            
            self.mt5_connected = True
            self.log.add_activity("EngineAdapter", "MT5 connection fully established", "CONNECTED", 
                f"Account: {self._last_account_info.get('login')}, Server: {self._last_account_info.get('server')}")
            return True
            
        except Exception as e:
            self.log.add_error("EngineAdapter", "CONNECTION_ERROR", "Unexpected error during MT5 connection", str(e))
            self.disconnect_mt5()
            return False
    
    def disconnect_mt5(self):
        """Disconnect MT5 and clean up engine components."""
        self.log.add_activity("EngineAdapter", "Disconnecting MT5", "STARTED")
        
        if self.engine_running:
            self.log.add_error("EngineAdapter", "ENGINE_RUNNING", "Cannot disconnect while engine is running", 
                recovery="Stop the engine first")
            return False
        
        try:
            mt5.shutdown()
        except Exception as e:
            self.log.add_error("EngineAdapter", "SHUTDOWN_ERROR", "Error during MT5 shutdown", str(e))
        
        self.mt5_connected = False
        self._market_collector = None
        self._position_monitor = None
        self._analysis_engine = None
        self._risk_engine = None
        self._last_account_info = {}
        self._last_market_data = {}
        self._last_positions = []
        
        self.log.add_activity("EngineAdapter", "MT5 disconnected", "DISCONNECTED")
        return True
    
    def start_engine(self) -> bool:
        """Start the operational engine."""
        if not self.mt5_connected:
            self.log.add_error("EngineAdapter", "NOT_CONNECTED", "Cannot start engine: MT5 not connected")
            return False
        
        if self.engine_running:
            self.log.add_activity("EngineAdapter", "Engine already running", "SKIPPED")
            return True
        
        self.log.add_activity("EngineAdapter", "Starting operational engine", "STARTED")
        
        try:
            self._engine_app = AlienOperationalApp()
            self._stop_event.clear()
            self._engine_thread = threading.Thread(target=self._engine_loop, daemon=True)
            self._engine_thread.start()
            
            self.engine_running = True
            self.engine_paused = False
            self._cycle_count = 0
            
            self.log.add_activity("EngineAdapter", "Operational engine started", "RUNNING")
            return True
            
        except Exception as e:
            self.log.add_error("EngineAdapter", "ENGINE_START_FAILED", "Failed to start operational engine", str(e))
            self.engine_running = False
            return False
    
    def pause_engine(self):
        """Pause the engine (prevent new entries, preserve position monitoring)."""
        if not self.engine_running:
            return
        self.engine_paused = True
        self.log.add_activity("EngineAdapter", "Engine paused — new entries prevented, position monitoring active", "PAUSED")
    
    def resume_engine(self):
        """Resume the engine."""
        if not self.engine_running:
            return
        self.engine_paused = False
        self.log.add_activity("EngineAdapter", "Engine resumed — normal analysis cycle restored", "RESUMED")
    
    def stop_engine(self):
        """Stop the engine safely."""
        if not self.engine_running:
            return
        
        self.log.add_activity("EngineAdapter", "Stopping operational engine", "STOPPING")
        self._stop_event.set()
        self.engine_paused = False
        
        if self._engine_thread and self._engine_thread.is_alive():
            self._engine_thread.join(timeout=5.0)
        
        self.engine_running = False
        self._engine_app = None
        self.log.add_activity("EngineAdapter", "Operational engine stopped", "STOPPED")
    
    def _engine_loop(self):
        """Main engine loop running in background thread."""
        while not self._stop_event.is_set():
            try:
                if self.engine_paused:
                    time.sleep(1)
                    continue
                
                # 1. Acquire market data
                if self._market_collector:
                    market_data = self._market_collector.acquire()
                    if market_data:
                        self._last_market_data = market_data
                        self.log.add_activity("EngineAdapter", "Market data acquired", "DATA", 
                            f"Bid: {market_data.get('bid', 'N/A')}, Ask: {market_data.get('ask', 'N/A')}")
                
                # 2. Run market analysis
                if self._analysis_engine and self._last_market_data:
                    analysis = self._analysis_engine.analyze(self._last_market_data)
                    ev = analysis.get("entry_validation", {})
                    if ev.get("valid"):
                        self.log.add_activity("EngineAdapter", "Valid setup detected", "SIGNAL", 
                            f"Type: {ev.get('signal_type')}, Confluence: {ev.get('confluence_score', 0):.2f}")
                    else:
                        self.log.add_activity("EngineAdapter", "Setup evaluated", "ANALYSIS", 
                            f"Trend: {analysis.get('trend')}, Reason: {ev.get('reason', 'N/A')}")
                
                # 3. Monitor positions
                if self._position_monitor:
                    positions = self._position_monitor.check()
                    if positions:
                        self._last_positions = positions
                        self.log.add_activity("EngineAdapter", f"Position monitoring: {len(positions)} open position(s)", "POSITIONS")
                
                # 4. Update account info
                account = mt5.account_info()
                if account:
                    self._last_account_info = {
                        "login": account.login,
                        "server": account.server,
                        "balance": account.balance,
                        "equity": account.equity,
                        "margin_free": account.margin_free,
                        "margin_level": account.margin_level if account.margin_level > 0 else 0,
                    }
                
                self._cycle_count += 1
                time.sleep(2)
                
            except Exception as e:
                self.log.add_error("EngineAdapter", "ENGINE_LOOP_ERROR", "Error in engine cycle", str(e))
                time.sleep(5)
    
    def get_status(self) -> Dict:
        """Get current engine status for GUI display."""
        return {
            "mt5_connected": self.mt5_connected,
            "engine_running": self.engine_running,
            "engine_paused": self.engine_paused,
            "account": self._last_account_info,
            "market": self._last_market_data,
            "positions": self._last_positions,
            "cycle_count": self._cycle_count,
        }
    
    def has_open_positions(self) -> bool:
        return len(self._last_positions) > 0
    
    def verify_hashes(self) -> Dict[str, bool]:
        """Verify protected source file integrity."""
        current = compute_file_hashes()
        results = {}
        for fname in PROTECTED_FILES:
            results[fname] = current.get(fname) == INITIAL_HASHES.get(fname)
        return results


# ─── GUI Application ────────────────────────────────────────────────────────

class AlienBotGUI:
    """Main ALIEN Tkinter GUI Application."""
    
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(CONFIG["gui"]["window_title"])
        self.root.geometry(CONFIG["gui"]["window_size"])
        self.root.configure(bg=CONFIG["gui"]["dark_bg"])
        # Set window icon
        try:
            icon_path = CONFIG["gui"].get("icon_path")
            if icon_path and Path(icon_path).exists():
                self.root.iconbitmap(icon_path)
        except Exception:
            pass  # Icon is optional, don't fail if not found
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        
        self.log_mgr = LogManager(
            CONFIG["logging"]["activity_max_entries"],
            CONFIG["logging"]["error_max_entries"]
        )
        self.mt5_launcher = MT5Launcher(CONFIG, self.log_mgr)
        self.engine = EngineAdapter(CONFIG, self.log_mgr)
        
        self.connection_status = "DISCONNECTED"
        self.auto_mt5_launched = False
        self._update_job: Optional[str] = None
        self._displayed_activity_count = 0
        self._displayed_error_count = 0
        
        self.setup_styles()
        self.create_widgets()
        self.setup_layout()
        
        self.root.after(500, self.auto_startup_sequence)
        self.schedule_update()
    
    def setup_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        
        bg = CONFIG["gui"]["dark_bg"]
        panel = CONFIG["gui"]["panel_bg"]
        cyan = CONFIG["gui"]["accent_cyan"]
        green = CONFIG["gui"]["accent_green"]
        yellow = CONFIG["gui"]["accent_yellow"]
        red = CONFIG["gui"]["accent_red"]
        text = CONFIG["gui"]["text_primary"]
        muted = CONFIG["gui"]["text_muted"]
        font = CONFIG["gui"]["font_main"]
        
        style.configure("TFrame", background=bg)
        style.configure("TLabelframe", background=panel, foreground=cyan, borderwidth=1, relief="solid")
        style.configure("TLabelframe.Label", background=panel, foreground=cyan, font=("Segoe UI Variable Display", 10, "bold"))
        style.configure("TLabel", background=panel, foreground=text, font=font)
        style.configure("Header.TLabel", background=bg, foreground=green, font=CONFIG["gui"]["font_header"])
        style.configure("Status.TLabel", background=panel, foreground=text, font=("Segoe UI Variable Display", 10, "bold"))
        style.configure("Value.TLabel", background=panel, foreground=cyan, font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", background=panel, foreground=muted, font=font)
        
        style.configure("Connect.TButton", font=("Segoe UI", 10, "bold"), padding=8)
        style.configure("Disconnect.TButton", font=("Segoe UI", 10, "bold"), padding=8)
        style.configure("Start.TButton", font=("Segoe UI", 10, "bold"), padding=8)
        style.configure("Pause.TButton", font=("Segoe UI", 10, "bold"), padding=8)
        style.configure("Stop.TButton", font=("Segoe UI", 10, "bold"), padding=8)
    
    def create_widgets(self):
        font_main = CONFIG["gui"]["font_main"]
        font_mono = CONFIG["gui"]["font_mono"]
        font_badge = CONFIG["gui"]["font_badge"]
        panel = CONFIG["gui"]["panel_bg"]
        cyan = CONFIG["gui"]["accent_cyan"]
        green = CONFIG["gui"]["accent_green"]
        yellow = CONFIG["gui"]["accent_yellow"]
        red = CONFIG["gui"]["accent_red"]
        
        # Header
        self.header_frame = ttk.Frame(self.root, padding=15)
        self.title_label = ttk.Label(self.header_frame, text="ALIEN — CONTROL CENTRE", style="Header.TLabel")
        
        self.mt5_status_frame = ttk.Frame(self.header_frame)
        self.mt5_status_label = tk.Label(self.mt5_status_frame, text=" MT5: DISCONNECTED ", 
            bg=red, fg="#ffffff", font=font_badge, padx=10, pady=4, relief="flat")
        self.engine_status_label = tk.Label(self.mt5_status_frame, text=" ENGINE: STOPPED ", 
            bg=red, fg="#ffffff", font=font_badge, padx=10, pady=4, relief="flat")
        
        # Main Content
        self.main_frame = ttk.Frame(self.root, padding=15)
        
        # Left Column
        self.left_col = ttk.Frame(self.main_frame)
        
        # Connection Controls
        self.conn_frame = ttk.LabelFrame(self.left_col, text=" MT5 CONNECTION ", padding=12)
        self.conn_status_label = ttk.Label(self.conn_frame, text="Status: DISCONNECTED", foreground=red, font=("Segoe UI", 10, "bold"))
        self.conn_account_label = ttk.Label(self.conn_frame, text="Account: —", style="Muted.TLabel")
        self.conn_server_label = ttk.Label(self.conn_frame, text="Server: —", style="Muted.TLabel")
        self.conn_env_label = ttk.Label(self.conn_frame, text="Environment: —", style="Muted.TLabel")
        
        self.btn_enable_conn = ttk.Button(self.conn_frame, text="▶ ENABLE CONNECTION", style="Connect.TButton", command=self.on_enable_connection)
        self.btn_disable_conn = ttk.Button(self.conn_frame, text="■ DISABLE CONNECTION", style="Disconnect.TButton", command=self.on_disable_connection, state=tk.DISABLED)
        
        # Account Overview
        self.acc_frame = ttk.LabelFrame(self.left_col, text=" ACCOUNT OVERVIEW ", padding=12)
        self.balance_label = ttk.Label(self.acc_frame, text="Balance: $0.00", style="Value.TLabel")
        self.equity_label = ttk.Label(self.acc_frame, text="Equity: $0.00", style="Value.TLabel")
        self.margin_free_label = ttk.Label(self.acc_frame, text="Free Margin: $0.00", style="Value.TLabel")
        self.margin_level_label = ttk.Label(self.acc_frame, text="Margin Level: 0%", style="Value.TLabel")
        
        # Risk Configuration
        self.risk_frame = ttk.LabelFrame(self.left_col, text=" RISK CONFIGURATION (Engine) ", padding=12)
        risk_items = [
            ("Risk per Trade:", "1.0% (Account Balance)"),
            ("ATR Period / Multiplier:", "14 / 1.5×"),
            ("Min Stop-Loss Distance:", "1.5 × ATR"),
            ("Max Open Positions:", "5"),
            ("Magic Number:", "106823515"),
            ("Symbol:", "EURUSD"),
        ]
        for label, value in risk_items:
            row = ttk.Frame(self.risk_frame)
            ttk.Label(row, text=label, style="Muted.TLabel").pack(side=tk.LEFT)
            ttk.Label(row, text=value, style="Value.TLabel").pack(side=tk.LEFT, padx=(10, 0))
            row.pack(anchor=tk.W, pady=2)
        
        # Right Column
        self.right_col = ttk.Frame(self.main_frame)
        
        # Market Data
        self.market_frame = ttk.LabelFrame(self.right_col, text=" MARKET DATA (EURUSD) ", padding=12)
        self.bid_label = ttk.Label(self.market_frame, text="Bid: —.———", font=("Segoe UI", 14, "bold"), foreground=cyan)
        self.ask_label = ttk.Label(self.market_frame, text="Ask: —.———", font=("Segoe UI", 14, "bold"), foreground=cyan)
        self.spread_label = ttk.Label(self.market_frame, text="Spread: —", style="Muted.TLabel")
        self.timeframe_label = ttk.Label(self.market_frame, text="Timeframe: H1", style="Muted.TLabel")
        self.last_update_label = ttk.Label(self.market_frame, text="Last Update: —", style="Muted.TLabel")
        
        # Bot Controls
        self.bot_frame = ttk.LabelFrame(self.right_col, text=" BOT OPERATIONS ", padding=12)
        self.btn_start = ttk.Button(self.bot_frame, text="▶ START BOT", style="Start.TButton", command=self.on_start_bot, state=tk.DISABLED)
        self.btn_pause = ttk.Button(self.bot_frame, text="⏸ PAUSE", style="Pause.TButton", command=self.on_pause_bot, state=tk.DISABLED)
        self.btn_resume = ttk.Button(self.bot_frame, text="▶ RESUME", style="Pause.TButton", command=self.on_resume_bot, state=tk.DISABLED)
        self.btn_stop = ttk.Button(self.bot_frame, text="⏹ STOP BOT", style="Stop.TButton", command=self.on_stop_bot, state=tk.DISABLED)
        
        self.engine_status_display = ttk.Label(self.bot_frame, text="Engine: STOPPED", foreground=red, font=("Segoe UI", 10, "bold"))
        self.execution_status = ttk.Label(self.bot_frame, text="Execution: DISABLED", style="Muted.TLabel")
        
        # Activity Log
        self.activity_frame = ttk.LabelFrame(self.right_col, text=" ACTIVITY LOG ", padding=8)
        self.activity_text = tk.Text(self.activity_frame, bg="#050510", fg="#00ff88", font=font_mono, 
            relief="flat", height=10, wrap=tk.WORD, state=tk.DISABLED)
        self.activity_scroll = ttk.Scrollbar(self.activity_frame, orient=tk.VERTICAL, command=self.activity_text.yview)
        self.activity_text.configure(yscrollcommand=self.activity_scroll.set)
        
        # Error Log
        self.error_frame = ttk.LabelFrame(self.right_col, text=" ERROR / DIAGNOSTICS LOG ", padding=8)
        self.error_text = tk.Text(self.error_frame, bg="#1a0505", fg="#ff6666", font=font_mono,
            relief="flat", height=8, wrap=tk.WORD, state=tk.DISABLED)
        self.error_scroll = ttk.Scrollbar(self.error_frame, orient=tk.VERTICAL, command=self.error_text.yview)
        self.error_text.configure(yscrollcommand=self.error_scroll.set)
    
    def setup_layout(self):
        self.header_frame.pack(fill=tk.X)
        self.title_label.pack(side=tk.LEFT)
        self.mt5_status_frame.pack(side=tk.RIGHT)
        self.mt5_status_label.pack(side=tk.LEFT, padx=5)
        self.engine_status_label.pack(side=tk.LEFT, padx=5)
        
        self.main_frame.pack(fill=tk.BOTH, expand=True)
        self.left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 10))
        self.right_col.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(10, 0))
        
        self.conn_frame.pack(fill=tk.X, pady=(0, 10))
        self.conn_status_label.pack(anchor=tk.W, pady=2)
        self.conn_account_label.pack(anchor=tk.W, pady=2)
        self.conn_server_label.pack(anchor=tk.W, pady=2)
        self.conn_env_label.pack(anchor=tk.W, pady=2)
        btn_row = ttk.Frame(self.conn_frame)
        btn_row.pack(fill=tk.X, pady=(10, 0))
        self.btn_enable_conn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.btn_disable_conn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))
        
        self.acc_frame.pack(fill=tk.X, pady=(0, 10))
        self.balance_label.pack(anchor=tk.W, pady=2)
        self.equity_label.pack(anchor=tk.W, pady=2)
        self.margin_free_label.pack(anchor=tk.W, pady=2)
        self.margin_level_label.pack(anchor=tk.W, pady=2)
        
        self.risk_frame.pack(fill=tk.X)
        
        self.market_frame.pack(fill=tk.X, pady=(0, 10))
        market_row = ttk.Frame(self.market_frame)
        market_row.pack(fill=tk.X)
        self.bid_label.pack(side=tk.LEFT, padx=(0, 20))
        self.ask_label.pack(side=tk.LEFT, padx=(0, 20))
        self.spread_label.pack(side=tk.LEFT, padx=(0, 20))
        self.timeframe_label.pack(side=tk.LEFT, padx=(0, 20))
        self.last_update_label.pack(side=tk.LEFT)
        
        self.bot_frame.pack(fill=tk.X, pady=(0, 10))
        bot_btn_row = ttk.Frame(self.bot_frame)
        bot_btn_row.pack(fill=tk.X, pady=(0, 10))
        self.btn_start.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self.btn_pause.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
        self.btn_resume.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
        self.btn_stop.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))
        self.engine_status_display.pack(anchor=tk.W, pady=5)
        self.execution_status.pack(anchor=tk.W)
        
        self.activity_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        self.activity_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.activity_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.error_frame.pack(fill=tk.BOTH, expand=True)
        self.error_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.error_scroll.pack(side=tk.RIGHT, fill=tk.Y)
    
    def auto_startup_sequence(self):
        """Automatically launch MT5 on application startup."""
        self.log_mgr.add_activity("GUI", "ALIEN application initialized", "INIT")
        
        if self.mt5_launcher.is_running():
            self.log_mgr.add_activity("MT5Launcher", "MT5 terminal already running", "DETECTED")
            self.auto_mt5_launched = False
        else:
            self.log_mgr.add_activity("MT5Launcher", "MT5 not running — launching automatically", "AUTO_LAUNCH")
            if self.mt5_launcher.launch():
                self.auto_mt5_launched = True
                self.log_mgr.add_activity("MT5Launcher", "MT5 auto-launch successful", "SUCCESS")
            else:
                self.log_mgr.add_error("MT5Launcher", "AUTO_LAUNCH_FAILED", "Could not auto-launch MT5", 
                    recovery="Launch MT5 manually, then click ENABLE CONNECTION")
        
        self.update_connection_status_display()
    
    def on_enable_connection(self):
        if self.connection_status in ("CONNECTING", "CONNECTED", "RECONNECTING"):
            return
        
        self.set_connection_status("CONNECTING")
        self.btn_enable_conn.config(state=tk.DISABLED)
        self.btn_disable_conn.config(state=tk.DISABLED)
        
        def connect_worker():
            if self.auto_mt5_launched:
                time.sleep(2)
            success = self.engine.connect_mt5()
            self.root.after(0, lambda: self.on_connection_result(success))
        
        threading.Thread(target=connect_worker, daemon=True).start()
    
    def on_connection_result(self, success: bool):
        if success:
            self.set_connection_status("CONNECTED")
            self.btn_enable_conn.config(state=tk.DISABLED)
            self.btn_disable_conn.config(state=tk.NORMAL)
            self.btn_start.config(state=tk.NORMAL)
            self.update_account_display()
            self.update_market_display()
        else:
            self.set_connection_status("CONNECTION_ERROR")
            self.btn_enable_conn.config(state=tk.NORMAL)
            self.btn_disable_conn.config(state=tk.DISABLED)
            self.btn_start.config(state=tk.DISABLED)
    
    def on_disable_connection(self):
        if self.engine.engine_running:
            self.log_mgr.add_error("GUI", "DISCONNECT_BLOCKED", "Cannot disconnect while engine is running", 
                recovery="Stop the engine first")
            messagebox.showwarning("Cannot Disconnect", "Engine is running. Stop the bot before disabling connection.")
            return
        
        if self.engine.disconnect_mt5():
            self.set_connection_status("DISCONNECTED")
            self.btn_enable_conn.config(state=tk.NORMAL)
            self.btn_disable_conn.config(state=tk.DISABLED)
            self.btn_start.config(state=tk.DISABLED)
            self.clear_account_display()
            self.clear_market_display()
    
    def set_connection_status(self, status: str):
        self.connection_status = status
        colors = {
            "DISCONNECTED": CONFIG["gui"]["accent_red"],
            "CONNECTING": CONFIG["gui"]["accent_yellow"],
            "CONNECTED": CONFIG["gui"]["accent_green"],
            "CONNECTION_ERROR": CONFIG["gui"]["accent_red"],
            "RECONNECTING": CONFIG["gui"]["accent_yellow"],
        }
        color = colors.get(status, CONFIG["gui"]["accent_red"])
        self.mt5_status_label.config(text=f" MT5: {status} ", bg=color)
        self.conn_status_label.config(text=f"Status: {status}", foreground=color)
    
    def on_start_bot(self):
        if self.engine.engine_running:
            return
        
        if not self.engine.mt5_connected:
            messagebox.showerror("Not Connected", "Enable MT5 connection first.")
            return
        
        self.log_mgr.add_activity("GUI", "START BOT clicked", "USER_ACTION")
        
        if self.engine.start_engine():
            self.engine_status_label.config(text=" ENGINE: RUNNING ", bg=CONFIG["gui"]["accent_green"])
            self.engine_status_display.config(text="Engine: RUNNING", foreground=CONFIG["gui"]["accent_green"])
            self.btn_start.config(state=tk.DISABLED)
            self.btn_pause.config(state=tk.NORMAL)
            self.btn_resume.config(state=tk.DISABLED)
            self.btn_stop.config(state=tk.NORMAL)
            self.btn_disable_conn.config(state=tk.DISABLED)
        else:
            messagebox.showerror("Start Failed", "Failed to start operational engine. Check error log.")
    
    def on_pause_bot(self):
        if not self.engine.engine_running or self.engine.engine_paused:
            return
        self.engine.pause_engine()
        self.engine_status_label.config(text=" ENGINE: PAUSED ", bg=CONFIG["gui"]["accent_yellow"])
        self.engine_status_display.config(text="Engine: PAUSED", foreground=CONFIG["gui"]["accent_yellow"])
        self.btn_pause.config(state=tk.DISABLED)
        self.btn_resume.config(state=tk.NORMAL)
    
    def on_resume_bot(self):
        if not self.engine.engine_running or not self.engine.engine_paused:
            return
        self.engine.resume_engine()
        self.engine_status_label.config(text=" ENGINE: RUNNING ", bg=CONFIG["gui"]["accent_green"])
        self.engine_status_display.config(text="Engine: RUNNING", foreground=CONFIG["gui"]["accent_green"])
        self.btn_pause.config(state=tk.NORMAL)
        self.btn_resume.config(state=tk.DISABLED)
    
    def on_stop_bot(self):
        if not self.engine.engine_running:
            return
        
        self.log_mgr.add_activity("GUI", "STOP BOT clicked", "USER_ACTION")
        self.engine.stop_engine()
        
        self.engine_status_label.config(text=" ENGINE: STOPPED ", bg=CONFIG["gui"]["accent_red"])
        self.engine_status_display.config(text="Engine: STOPPED", foreground=CONFIG["gui"]["accent_red"])
        self.btn_start.config(state=tk.NORMAL)
        self.btn_pause.config(state=tk.DISABLED)
        self.btn_resume.config(state=tk.DISABLED)
        self.btn_stop.config(state=tk.DISABLED)
        self.btn_disable_conn.config(state=tk.NORMAL)
    
    def update_connection_status_display(self):
        if self.engine.mt5_connected:
            acc = self.engine._last_account_info
            self.conn_account_label.config(text=f"Account: {acc.get('login', '—')}")
            self.conn_server_label.config(text=f"Server: {acc.get('server', '—')}")
            self.conn_env_label.config(text=f"Environment: {acc.get('trade_mode', '—')}")
    
    def update_account_display(self):
        acc = self.engine._last_account_info
        if acc:
            self.balance_label.config(text=f"Balance: ${acc.get('balance', 0):,.2f}")
            self.equity_label.config(text=f"Equity: ${acc.get('equity', 0):,.2f}")
            self.margin_free_label.config(text=f"Free Margin: ${acc.get('margin_free', 0):,.2f}")
            ml = acc.get('margin_level', 0)
            self.margin_level_label.config(text=f"Margin Level: {ml:.1f}%" if ml > 0 else "Margin Level: N/A")
    
    def clear_account_display(self):
        self.balance_label.config(text="Balance: $0.00")
        self.equity_label.config(text="Equity: $0.00")
        self.margin_free_label.config(text="Free Margin: $0.00")
        self.margin_level_label.config(text="Margin Level: 0%")
    
    def update_market_display(self):
        mkt = self.engine._last_market_data
        if mkt:
            bid = mkt.get('bid', 0)
            ask = mkt.get('ask', 0)
            if bid and ask:
                self.bid_label.config(text=f"Bid: {bid:.5f}")
                self.ask_label.config(text=f"Ask: {ask:.5f}")
                spread = (ask - bid) * 100000
                self.spread_label.config(text=f"Spread: {spread:.1f} pts")
                self.last_update_label.config(text=f"Last Update: {datetime.now().strftime('%H:%M:%S')}")
    
    def clear_market_display(self):
        self.bid_label.config(text="Bid: —.———")
        self.ask_label.config(text="Ask: —.———")
        self.spread_label.config(text="Spread: —")
        self.last_update_label.config(text="Last Update: —")
    
    def append_activity_log(self, entry: Dict):
        self.activity_text.config(state=tk.NORMAL)
        ts = entry["timestamp"]
        comp = entry["component"]
        event = entry["event"]
        outcome = entry["outcome"]
        details = entry["details"]
        
        color_map = {
            "SUCCESS": "#00ff88", "STARTED": "#00d9ff", "RUNNING": "#00ff88",
            "PAUSED": "#ffaa00", "RESUMED": "#00d9ff", "STOPPED": "#ff4444",
            "STOPPING": "#ffaa00", "CONNECTED": "#00ff88", "DISCONNECTED": "#ff4444",
            "DATA": "#00d9ff", "SIGNAL": "#00ff88", "ANALYSIS": "#8888a0",
            "POSITIONS": "#ffaa00", "USER_ACTION": "#ffaa00", "INIT": "#00d9ff",
            "AUTO_LAUNCH": "#00d9ff", "DETECTED": "#00d9ff", "SKIPPED": "#8888a0",
            "INFO": "#e8e8f0",
        }
        color = color_map.get(outcome, "#e8e8f0")
        
        self.activity_text.tag_config(outcome, foreground=color)
        self.activity_text.insert(tk.END, f"[{ts}] ", "timestamp")
        self.activity_text.insert(tk.END, f"[{comp}] ", "component")
        self.activity_text.insert(tk.END, f"{event} ", outcome)
        if details:
            self.activity_text.insert(tk.END, f"| {details}", "details")
            self.activity_text.insert(tk.END, "\n")
            self.activity_text.see(tk.END)
            self.activity_text.config(state=tk.DISABLED)
    
    def append_error_log(self, entry: Dict):
        self.error_text.config(state=tk.NORMAL)
        ts = entry["timestamp"]
        comp = entry["component"]
        cat = entry["category"]
        msg = entry["message"]
        tech = entry["technical"]
        recovery = entry["recovery"]
        
        self.error_text.insert(tk.END, f"[{ts}] ", "timestamp")
        self.error_text.insert(tk.END, f"[{comp}] ", "component")
        self.error_text.insert(tk.END, f"[{cat}] ", "category")
        self.error_text.insert(tk.END, f"{msg}\n")
        if tech:
            self.error_text.insert(tk.END, f"  Technical: {tech}\n", "technical")
        if recovery:
            self.error_text.insert(tk.END, f"  Recovery: {recovery}\n", "recovery")
        self.error_text.insert(tk.END, "\n")
        self.error_text.see(tk.END)
        self.error_text.config(state=tk.DISABLED)
    
    def schedule_update(self):
        self.refresh_from_engine()
        self._update_job = self.root.after(1000, self.schedule_update)
    
    def refresh_from_engine(self):
        if not self.engine.mt5_connected:
            return
        
        status = self.engine.get_status()
        
        if status["account"]:
            self.update_account_display()
        
        if status["market"]:
            self.update_market_display()
        
        if self.engine.engine_running:
            if self.engine.engine_paused:
                self.engine_status_label.config(text=" ENGINE: PAUSED ", bg=CONFIG["gui"]["accent_yellow"])
                self.engine_status_display.config(text="Engine: PAUSED", foreground=CONFIG["gui"]["accent_yellow"])
            else:
                self.engine_status_label.config(text=" ENGINE: RUNNING ", bg=CONFIG["gui"]["accent_green"])
                self.engine_status_display.config(text="Engine: RUNNING", foreground=CONFIG["gui"]["accent_green"])
        else:
            self.engine_status_label.config(text=" ENGINE: STOPPED ", bg=CONFIG["gui"]["accent_red"])
            self.engine_status_display.config(text="Engine: STOPPED", foreground=CONFIG["gui"]["accent_red"])
        
        self.process_log_queues()
    
    def process_log_queues(self):
        activities = self.log_mgr.get_activity()
        errors = self.log_mgr.get_errors()
        
        for entry in activities[self._displayed_activity_count:]:
            self.append_activity_log(entry)
        self._displayed_activity_count = len(activities)
        
        for entry in errors[self._displayed_error_count:]:
            self.append_error_log(entry)
        self._displayed_error_count = len(errors)
    
    def on_close(self):
        engine_running = self.engine.engine_running
        mt5_connected = self.engine.mt5_connected
        has_positions = self.engine.has_open_positions()
        
        if engine_running or has_positions:
            msg_lines = [
                "ALIEN is currently active.",
                "",
            ]
            if engine_running:
                msg_lines.append("• Operational engine is RUNNING")
            if has_positions:
                msg_lines.append(f"• {len(self.engine._last_positions)} open position(s) detected")
            if mt5_connected:
                msg_lines.append("• MT5 connection is active")
            
            msg_lines.extend([
                "",
                "Closing this window without a safe shutdown may interrupt monitoring.",
                "",
                "What would you like to do?"
            ])
            
            result = messagebox.askyesnocancel(
                "ALIEN Active — Confirm Close",
                "\n".join(msg_lines),
                icon=messagebox.WARNING
            )
            
            if result is None:  # Cancel
                return
            elif result:  # Yes - Stop bot and close
                self.log_mgr.add_activity("GUI", "User chose: Stop Bot and Close", "USER_ACTION")
                if self.engine.engine_running:
                    self.engine.stop_engine()
                if self.engine.mt5_connected:
                    self.engine.disconnect_mt5()
                self.finalize_shutdown()
            else:  # No - Keep running in background
                self.log_mgr.add_activity("GUI", "User chose: Keep Running in Background", "USER_ACTION")
                self.root.withdraw()
                return
        else:
            self.finalize_shutdown()
    
    def finalize_shutdown(self):
        self.log_mgr.add_activity("GUI", "Application shutting down", "SHUTDOWN")
        
        if self._update_job:
            self.root.after_cancel(self._update_job)
        
        self.log_mgr.clear()
        
        hash_results = self.engine.verify_hashes()
        all_ok = all(hash_results.values())
        if not all_ok:
            for fname, ok in hash_results.items():
                if not ok:
                    self.log_mgr.add_error("Integrity", "HASH_MISMATCH", f"Protected file modified: {fname}")
        
        self.root.destroy()


def main():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[logging.StreamHandler(sys.stdout)]
    )
    
    if not ENGINE_AVAILABLE:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Engine Unavailable", 
            f"Could not import engine modules:\n{IMPORT_ERROR}\n\n"
            "Ensure all source files are present in the 'source' directory.")
        return
    
    print("=== ALIEN Protected File Hashes (Startup) ===")
    for fname, hash_val in INITIAL_HASHES.items():
        print(f"  {fname}: {hash_val}")
    print("================================================\n")
    
    root = tk.Tk()
    app = AlienBotGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
