#!/usr/bin/env python3
"""
dashboard.py — AlienBot Web-based Dashboard Server
Runs on http://localhost:8080
Provides graphical interface for bot monitoring and control.
"""

from flask import Flask, jsonify, render_template_string, request, redirect, url_for
from flask_cors import CORS
import threading
import time
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional

# Import MT5 and bot components
import MetaTrader5 as mt5

app = Flask(__name__)
CORS(app)  # Allow cross-origin requests for local development

# Global state for bot control
bot_state = {
    "running": False,
    "paused": False,
    "stopping": False,
    "status": "stopped",
    "last_update": datetime.now().isoformat(),
    "error": None
}

# MT5 connection state
mt5_state = {
    "connected": False,
    "account_info": None,
    "symbol_info": None,
    "positions": [],
    "last_tick": None,
    "error": None
}

# Configuration
CONFIG = {
    "selected_environment": "demo",
    "symbol": "EURUSD",
    "magic_number": 106823515,
    "max_positions": 5,
    "risk_percent": 1.0,
    "max_exposure_percent": 20.0,
    "atry_period": 14,
    "atry_smoothing": "wilder",
    "min_sl_atr_multiplier": 1.5
}

ENVIRONMENT_NAMES = {
    0: "DEMO",
    1: "CONTEST", 
    2: "LIVE"
}

# ============================================================================
# MT5 Helper Functions
# ============================================================================

def check_mt5_connection() -> bool:
    """Check if MT5 is initialized and connected."""
    if not mt5.initialize():
        return False
    return mt5.account_info() is not None

def get_account_info() -> Optional[Dict]:
    """Get current account information."""
    if mt5_state["connected"]:
        info = mt5.account_info()
        if info:
            return {
                "login": info.login,
                "server": info.server,
                "balance": float(info.balance) if info.balance else 0.0,
                "equity": float(info.equity) if info.equity else 0.0,
                "free_margin": float(info.margin_free) if info.margin_free else 0.0,
                "margin_level": float(info.margin_level) if info.margin_level else 0.0,
                "trade_mode": info.trade_mode,
                "trade_mode_name": ENVIRONMENT_NAMES.get(info.trade_mode, "UNKNOWN")
            }
    return None

def get_symbol_info(symbol: str) -> Optional[Dict]:
    """Get symbol information."""
    if mt5_state["connected"]:
        info = mt5.symbol_info(symbol)
        if info:
            return {
                "name": info.name,
                "digits": info.digits,
                "point": float(info.point) if info.point else 0.0,
                "trade_mode": info.trade_mode,
                "volume_min": float(getattr(info, 'volume_min', 0.01)),
                "volume_max": getattr(info, 'volume_max', 0.0),
                "volume_step": float(info.volume_step) if info.volume_step else 0.0,
                "trade_mode": info.trade_mode,
                "expiration_mode": getattr(info, 'expiration_mode', 0),
                "expiration_time": getattr(info, 'expiration_time', 0)
            }
    return None

def get_current_tick(symbol: str) -> Optional[Dict]:
    """Get current tick for symbol."""
    if mt5_state["connected"]:
        tick = mt5.symbol_info_tick(symbol)
        if tick:
            return {
                "bid": float(tick.bid) if tick.bid else 0.0,
                "ask": float(tick.ask) if tick.ask else 0.0,
                "time": tick.time,
                "volume": float(tick.volume) if tick.volume else 0.0
            }
    return None

def get_open_positions(magic: int = None) -> list:
    """Get open positions."""
    positions = []
    try:
        result = mt5.positions_get(magic=magic)
        if result is None:
            return []
        for pos in result:
            positions.append({
                "ticket": pos.ticket,
                "symbol": pos.symbol,
                "type": pos.type,
                "volume": float(pos.volume) if pos.volume else 0.0,
                "price": float(pos.price_open) if pos.price_open else 0.0,
                "sl": float(pos.sl) if pos.sl else 0.0,
                "tp": float(pos.tp) if pos.tp else 0.0,
                "profit": float(pos.profit) if pos.profit else 0.0,
                "magic": pos.magic,
                "time": pos.time,
                "comment": pos.comment
            })
    except Exception:
        pass
    return positions

def get_historical_candles(symbol: str, timeframe, count: int = 100) -> list:
    """Get historical candle data."""
    rates = mt5.copy_rates_from_pos(symbol, timeframe, 0, count)
    if rates is None:
        return []
    candles = []
    for rate in rates:
        candles.append({
            "time": int(rate["time"]),
            "open": float(rate["open"]),
            "high": float(rate["high"]),
            "low": float(rate["low"]),
            "close": float(rate["close"]),
            "volume": float(rate["volume"])
        })
    return candles

# ============================================================================
# Bot Control Functions
# ============================================================================

def initialize_mt5() -> bool:
    """Initialize MT5 connection with safety checks."""
    global mt5_state
    
    if not mt5.initialize():
        mt5_state["connected"] = False
        mt5_state["error"] = "MT5 initialization failed"
        return False
    
    account = mt5.account_info()
    if not account:
        mt5_state["connected"] = False
        mt5_state["error"] = "No account information available"
        return False
    
    # Verify environment matches CONFIG
    required_mode = 0  # DEMO
    if CONFIG["selected_environment"] == "live":
        required_mode = 2
    elif CONFIG["selected_environment"] == "contest":
        required_mode = 1
    
    if account.trade_mode != required_mode:
        mt5_state["connected"] = False
        mt5_state["error"] = f"Account mode mismatch: expected {ENVIRONMENT_NAMES.get(required_mode, 'UNKNOWN')}, got {ENVIRONMENT_NAMES.get(account.trade_mode, 'UNKNOWN')}"
        return False
    
    mt5_state["connected"] = True
    mt5_state["account_info"] = get_account_info()
    mt5_state["symbol_info"] = get_symbol_info(CONFIG["symbol"])
    mt5_state["error"] = None
    
    return True

def update_mt5_state():
    """Update MT5 state."""
    if mt5_state["connected"]:
        mt5_state["account_info"] = get_account_info()
        mt5_state["symbol_info"] = get_symbol_info(CONFIG["symbol"])
        mt5_state["last_tick"] = get_current_tick(CONFIG["symbol"])
        mt5_state["positions"] = get_open_positions(CONFIG["magic_number"])

def run_bot_cycle():
    """Run a single bot cycle (for monitoring when running)."""
    update_mt5_state()
    # In monitoring mode, we don't execute trades
    # Just verify connection and update state
    return {
        "status": "monitoring",
        "tick": mt5_state["last_tick"],
        "connection": mt5_state["connected"]
    }

def bot_main_loop():
    """Main bot loop running in background thread."""
    global bot_state
    
    if not initialize_mt5():
        bot_state["status"] = "error"
        bot_state["error"] = mt5_state.get("error", "Initialization failed")
        return
    
    bot_state["status"] = "running"
    bot_state["running"] = True
    
    while bot_state["running"] and not bot_state["stopping"]:
        if bot_state["paused"]:
            time.sleep(0.5)
            continue
        
        try:
            # Update state
            update_mt5_state()
            
            # Log cycle
            bot_state["last_update"] = datetime.now().isoformat()
            
            # Operational check - but order execution remains DISABLED
            # Just monitoring and logging
            run_bot_cycle()
            
        except Exception as e:
            bot_state["error"] = str(e)
        
        time.sleep(2)  # 2-second cycle
    
    mt5.shutdown()
    bot_state["running"] = False
    bot_state["stopping"] = False

# ============================================================================
# Routes
# ============================================================================

@app.route('/')
def dashboard():
    """Main dashboard page."""
    return render_template_string(DASHBOARD_HTML)

@app.route('/api/status')
def api_status():
    """Get current bot status."""
    try:
        update_mt5_state()
        return jsonify({
            "bot_running": bot_state["running"],
            "bot_paused": bot_state["paused"],
            "bot_status": bot_state["status"],
            "last_update": bot_state["last_update"],
            "mt5_connected": mt5_state["connected"],
            "error": bot_state.get("error"),
            "config": CONFIG
        })
    except Exception as e:
        return jsonify({
            "bot_running": bot_state["running"],
            "bot_paused": bot_state["paused"],
            "bot_status": bot_state["status"],
            "mt5_connected": False,
            "error": str(e)
        }), 200

@app.route('/api/account')
def api_account():
    """Get account information."""
    try:
        update_mt5_state()
        return jsonify({
            "connected": mt5_state["connected"],
            "account_info": mt5_state["account_info"],
            "symbol_info": mt5_state["symbol_info"]
        })
    except Exception as e:
        return jsonify({
            "connected": False,
            "account_info": None,
            "symbol_info": None,
            "error": str(e)
        }), 200

@app.route('/api/market')
def api_market():
    """Get current market data."""
    try:
        update_mt5_state()
        return jsonify({
            "connected": mt5_state["connected"],
            "symbol": CONFIG["symbol"],
            "tick": mt5_state["last_tick"],
            "symbol_info": mt5_state["symbol_info"]
        })
    except Exception as e:
        return jsonify({
            "connected": False,
            "symbol": CONFIG["symbol"],
            "tick": None,
            "symbol_info": None,
            "error": str(e)
        }), 200

@app.route('/api/positions')
def api_positions():
    """Get open positions."""
    try:
        update_mt5_state()
        return jsonify({
            "positions": mt5_state["positions"],
            "count": len(mt5_state["positions"])
        })
    except Exception as e:
        return jsonify({
            "positions": [],
            "count": 0,
            "error": str(e)
        }), 200

@app.route('/api/risk')
def api_risk():
    """Get risk configuration."""
    return jsonify({
        "risk_percent": CONFIG["risk_percent"],
        "risk_reference": "Account balance",
        "atry_period": CONFIG["atry_period"],
        "atry_timeframe": "Current chart timeframe",
        "atry_smoothing": CONFIG["atry_smoothing"],
        "min_sl_atr_multiplier": CONFIG["min_sl_atr_multiplier"],
        "max_exposure_percent": CONFIG["max_exposure_percent"],
        "max_positions": CONFIG["max_positions"]
    })

@app.route('/api/logs')
def api_logs():
    """Get recent log entries."""
    log_file = Path("C:/Users/Hp extra/Desktop/AlienbotDashboard/logs/operational_trade.log")
    if log_file.exists():
        try:
            with open(log_file, 'r') as f:
                lines = f.readlines()[-50:]  # Last 50 lines
                return jsonify({"logs": [l.strip() for l in lines]})
        except:
            pass
    return jsonify({"logs": []})

@app.route('/api/control/start', methods=['POST'])
def api_start():
    """Start the bot."""
    if bot_state["running"]:
        return jsonify({"status": "already_running"})
    
    bot_state["running"] = True
    bot_state["stopping"] = False
    bot_state["status"] = "starting"
    bot_state["error"] = None
    
    # Start the bot in a new thread
    thread = threading.Thread(target=bot_main_loop, daemon=True)
    thread.start()
    
    return jsonify({"status": "started", "message": "Bot started successfully"})

@app.route('/api/control/pause', methods=['POST'])
def api_pause():
    """Pause the bot."""
    if not bot_state["running"]:
        return jsonify({"status": "not_running"})
    
    bot_state["paused"] = True
    bot_state["status"] = "paused"
    return jsonify({"status": "paused", "message": "Bot paused"})

@app.route('/api/control/resume', methods=['POST'])
def api_resume():
    """Resume the bot."""
    if not bot_state["running"]:
        return jsonify({"status": "not_running"})
    
    bot_state["paused"] = False
    bot_state["status"] = "running"
    return jsonify({"status": "resumed", "message": "Bot resumed"})

@app.route('/api/control/stop', methods=['POST'])
def api_stop():
    """Stop the bot."""
    if not bot_state["running"]:
        return jsonify({"status": "not_running"})
    
    bot_state["stopping"] = True
    bot_state["running"] = False
    
    # Shutdown MT5 connection
    try:
        mt5.shutdown()
    except:
        pass
    
    bot_state["status"] = "stopped"
    bot_state["stopping"] = False
    mt5_state["connected"] = False
    
    return jsonify({"status": "stopped", "message": "Bot stopped and MT5 disconnected"})

@app.route('/api/health')
def api_health():
    """Health check endpoint."""
    return jsonify({
        "status": "healthy",
        "timestamp": datetime.now().isoformat()
    })

# ============================================================================
# Dashboard HTML Template
# ============================================================================

DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AlienBot Dashboard</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            background: linear-gradient(135deg, #0a0a1a 0%, #1a1a2e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 20px;
        }
        .container {
            max-width: 1400px;
            margin: 0 auto;
        }
        .header {
            text-align: center;
            margin-bottom: 30px;
            padding: 20px;
            background: rgba(255, 255, 255, 0.05);
            border-radius: 16px;
            backdrop-filter: blur(10px);
        }
        .header h1 {
            font-size: 2.5rem;
            background: linear-gradient(90deg, #00d9ff, #00ff88);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
            font-weight: 700;
        }
        .status-indicator {
            display: inline-block;
            width: 12px;
            height: 12px;
            border-radius: 50%;
            margin-right: 8px;
            animation: pulse 2s infinite;
        }
        .status-running { background: #00ff88; box-shadow: 0 0 10px #00ff88; }
        .status-paused { background: #ffaa00; box-shadow: 0 0 10px #ffaa00; }
        .status-stopped { background: #666; box-shadow: 0 0 10px #666; }
        .status-error { background: #ff4444; box-shadow: 0 0 10px #ff4444; }
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.5; }
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 20px;
            margin-bottom: 20px;
        }
        .card {
            background: rgba(255, 255, 255, 0.08);
            border-radius: 16px;
            padding: 24px;
            backdrop-filter: blur(10px);
            border: 1px solid rgba(255, 255, 255, 0.1);
            transition: transform 0.3s, box-shadow 0.3s;
        }
        .card:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
        }
        .card h2 {
            font-size: 1.1rem;
            color: #888;
            margin-bottom: 16px;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .card h2 span {
            color: #00d9ff;
        }
        .status-row {
            display: flex;
            justify-content: space-between;
            padding: 12px 0;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        .status-row:last-child {
            border-bottom: none;
        }
        .status-label {
            color: #888;
        }
        .status-value {
            font-weight: 600;
        }
        .controls {
            display: flex;
            gap: 12px;
            flex-wrap: wrap;
        }
        .btn {
            padding: 12px 24px;
            border: none;
            border-radius: 8px;
            font-size: 1rem;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.3s;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .btn-start { background: linear-gradient(90deg, #00ff88, #00d9ff); color: #000; }
        .btn-pause { background: linear-gradient(90deg, #ffaa00, #ff6600); color: #000; }
        .btn-resume { background: linear-gradient(90deg, #00d9ff, #00ff88); color: #000; }
        .btn-stop { background: linear-gradient(90deg, #ff4444, #cc0000); color: #fff; }
        .btn:disabled {
            opacity: 0.5;
            cursor: not-allowed;
        }
        .btn:hover:not(:disabled) {
            transform: scale(1.05);
            box-shadow: 0 4px 16px rgba(0, 0, 0, 0.3);
        }
        .price-display {
            font-size: 2.5rem;
            font-weight: 700;
            text-align: center;
            padding: 20px 0;
        }
        .bid-ask {
            display: flex;
            justify-content: center;
            gap: 30px;
            margin-top: 10px;
        }
        .bid, .ask {
            text-align: center; }
        .bid span { color: #00ff88; }
        .ask span { color: #ff4444; }
        .risk-grid {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 16px;
        }
        .risk-item {
            text-align: center;
            padding: 16px;
            background: rgba(0, 255, 136, 0.1);
            border-radius: 12px;
        }
        .risk-value {
            font-size: 1.8rem;
            font-weight: 700;
            color: #00ff88;
        }
        .risk-label {
            font-size: 0.9rem;
            color: #888;
            margin-top: 4px;
        }
        .positions-table {
            width: 100%;
            border-collapse: collapse;
        }
        .positions-table th,
        .positions-table td {
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        .positions-table th {
            color: #888;
            font-weight: 600;
            font-size: 0.9rem;
        }
        .empty-state {
            text-align: center;
            padding: 40px;
            color: #666;
        }
        .error-message {
            background: rgba(255, 68, 68, 0.2);
            border: 1px solid #ff4444;
            border-radius: 8px;
            padding: 16px;
            margin-top: 16px;
            color: #ff6666;
        }
        .log-container {
            max-height: 300px;
            overflow-y: auto;
            font-family: 'Consolas', 'Monaco', monospace;
            font-size: 0.85rem;
            background: rgba(0, 0, 0, 0.3);
            border-radius: 8px;
            padding: 12px;
        }
        .log-line {
            padding: 4px 0;
            border-bottom: 1px solid rgba(255, 255, 255, 0.05);
        }
        .log-line .info { color: #00d9ff; }
        .log-line .warning { color: #ffaa00; }
        .log-line .error { color: #ff4444; }
        .disabled-badge {
            display: inline-block;
            padding: 4px 12px;
            background: rgba(255, 68, 68, 0.2);
            color: #ff6666;
            border-radius: 20px;
            font-size: 0.85rem;
        }
        .fresh-badge {
            display: inline-block;
            padding: 4px 12px;
            background: rgba(0, 255, 136, 0.2);
            color: #00ff88;
            border-radius: 20px;
            font-size: 0.85rem;
        }
    </style>
</head>
<body>
    <div class="container">
        <!-- Header -->
        <div class="header">
            <h1>🤖 ALIENBOT</h1>
            <p style="color: #666; margin-top: 8px;">MT5 Trading Dashboard</p>
        </div>

        <!-- Status Cards -->
        <div class="grid">
            <!-- Bot Status Card -->
            <div class="card">
                <h2><span>🤖</span> Bot Status</h2>
                <div class="status-row">
                    <span class="status-label">Status</span>
                    <span class="status-value" id="bot-status">
                        <span class="status-indicator status-stopped"></span>
                        Stopped
                    </span>
                </div>
                <div class="status-row">
                    <span class="status-label">Environment</span>
                    <span class="status-value" id="bot-env">Loading...</span>
                </div>
                <div class="status-row">
                    <span class="status-label">Position</span>
                    <span class="status-value" id="bot-position">Ready</span>
                </div>
            </div>

            <!-- MT5 Connection Card -->
            <div class="card">
                <h2><span>📡</span> MT5 Connection</h2>
                <div class="status-row">
                    <span class="status-label">Connection</span>
                    <span class="status-value" id="mt5-connected">
                        <span class="status-indicator status-stopped"></span>
                        Disconnected
                    </span>
                </div>
                <div class="status-row">
                    <span class="status-label">Account</span>
                    <span class="status-value" id="mt5-account">---</span>
                </div>
                <div class="status-row">
                    <span class="status-label">Server</span>
                    <span class="status-value" id="mt5-server">---</span>
                </div>
            </div>

            <!-- Market Data Card -->
            <div class="card">
                <h2><span>📈</span> Market Data</h2>
                <div class="price-display" id="symbol">EURUSD</div>
                <div class="bid-ask">
                    <div class="bid">Bid: <span id="bid-price">---.----</span></div>
                    <div class="ask">Ask: <span id="ask-price">---.----</span></div>
                </div>
                <div class="status-row" style="margin-top: 16px;">
                    <span class="status-label">Last Update</span>
                    <span class="status-value" id="last-update">---</span>
                </div>
            </div>

            <!-- Account Overview Card -->
            <div class="card">
                <h2><span>💰</span> Account Overview</h2>
                <div class="status-row">
                    <span class="status-label">Balance</span>
                    <span class="status-value" id="balance">---.--</span>
                </div>
                <div class="status-row">
                    <span class="status-label">Equity</span>
                    <span class="status-value" id="equity">---.--</span>
                </div>
                <div class="status-row">
                    <span class="status-label">Free Margin</span>
                    <span class="status-value" id="free-margin">---.--</span>
                </div>
                <div class="status-row">
                    <span class="status-label">Margin Level</span>
                    <span class="status-value" id="margin-level">---%</span>
                </div>
            </div>

            <!-- Risk Configuration Card -->
            <div class="card">
                <h2><span>⚖️</span> Risk Management</h2>
                <div class="risk-grid">
                    <div class="risk-item">
                        <div class="risk-value" id="risk-percent">1.0%</div>
                        <div class="risk-label">Risk per Trade</div>
                    </div>
                    <div class="risk-item">
                        <div class="risk-value" id="atr-period">14</div>
                        <div class="risk-label">ATR Period</div>
                    </div>
                    <div class="risk-item">
                        <div class="risk-value" id="min-sl">1.5×ATR</div>
                        <div class="risk-label">Min SL Multiplier</div>
                    </div>
                    <div class="risk-item">
                        <div class="risk-value" id="max-slots">5</div>
                        <div class="risk-label">Max Positions</div>
                    </div>
                </div>
                <div style="margin-top: 16px; padding: 12px; background: rgba(255, 68, 68, 0.1); border-radius: 8px; text-align: center;">
                    <span class="disabled-badge">ORDER EXECUTION DISABLED</span>
                </div>
            </div>

            <!-- Bot Controls Card -->
            <div class="card">
                <h2><span>🎮</span> Bot Controls</h2>
                <div class="controls" style="flex-direction: column; align-items: stretch;">
                    <button class="btn btn-start" onclick="startBot()">▶ Start Bot</button>
                    <button class="btn btn-pause" onclick="pauseBot()" style="display:none;">⏸ Pause</button>
                    <button class="btn btn-resume" onclick="resumeBot()" style="display:none;">▶ Resume</button>
                    <button class="btn btn-stop" onclick="stopBot()">⏹ Stop</button>
                </div>
            </div>

            <!-- Open Positions Card -->
            <div class="card">
                <h2><span>📊</span> Open Positions</h2>
                <div id="positions-container">
                    <table class="positions-table">
                        <thead>
                            <tr>
                                <th>Symbol</th>
                                <th>Side</th>
                                <th>Volume</th>
                                <th>SL</th>
                            </tr>
                        </thead>
                        <tbody id="positions-body">
                            <tr><td colspan="4" class="empty-state">No open positions</td></tr>
                        </tbody>
                    </table>
                </div>
            </div>

            <!-- Activity Log Card -->
            <div class="card" style="grid-column: span 2;">
                <h2><span>📋</span> Activity Log</h2>
                <div class="log-container" id="log-container">
                    <div class="log-line info">Loading logs...</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        let refreshInterval;

        function updateDashboard() {
            fetch('/api/status')
                .then(r => r.json())
                .then(data => {
                    // Bot Status
                    const statusEl = document.getElementById('bot-status');
                    const indicator = statusEl.querySelector('.status-indicator');
                    const envEl = document.getElementById('bot-env');
                    const posEl = document.getElementById('bot-position');
                    
                    if (data.bot_running && !data.bot_paused) {
                        indicator.className = 'status-indicator status-running';
                        statusEl.innerHTML = '<span class="status-indicator status-running"></span>Running';
                        posEl.textContent = 'Active';
                        envEl.textContent = data.config.selected_environment.toUpperCase();
                    } else if (data.bot_paused) {
                        indicator.className = 'status-indicator status-paused';
                        statusEl.innerHTML = '<span class="status-indicator status-paused"></span>Paused';
                        posEl.textContent = 'Paused';
                        envEl.textContent = data.config.selected_environment.toUpperCase();
                    } else {
                        indicator.className = 'status-indicator status-stopped';
                        statusEl.innerHTML = '<span class="status-indicator status-stopped"></span>Stopped';
                        posEl.textContent = 'Ready';
                    }
                });

            fetch('/api/account')
                .then(r => r.json())
                .then(data => {
                    const accEl = document.getElementById('mt5-connected');
                    const accNum = document.getElementById('mt5-account');
                    const serverEl = document.getElementById('mt5-server');
                    
                    if (data.connected && data.account_info) {
                        accEl.innerHTML = '<span class="status-indicator status-running"></span>Connected';
                        accNum.textContent = data.account_info.login || '---';
                        serverEl.textContent = data.account_info.server || '---';
                        
                        // Account details
                        if (data.account_info) {
                            document.getElementById('balance').textContent = 
                                (data.account_info.balance || 0).toFixed(2);
                            document.getElementById('equity').textContent = 
                                (data.account_info.equity || 0).toFixed(2);
                            document.getElementById('free-margin').textContent = 
                                (data.account_info.free_margin || 0).toFixed(2);
                            document.getElementById('margin-level').textContent = 
                                (data.account_info.margin_level || 0).toFixed(1) + '%';
                        }
                    } else {
                        accEl.innerHTML = '<span class="status-indicator status-stopped"></span>Disconnected';
                        accNum.textContent = '---';
                        serverEl.textContent = '---';
                    }
                });

            fetch('/api/market')
                .then(r => r.json())
                .then(data => {
                    if (data.connected && data.tick) {
                        document.getElementById('symbol').textContent = data.symbol;
                        document.getElementById('bid-price').textContent = 
                            data.tick.bid ? data.tick.bid.toFixed(4) : '---';
                        document.getElementById('ask-price').textContent = 
                            data.tick.ask ? data.tick.ask.toFixed(4) : '---';
                    }
                });

            fetch('/api/positions')
                .then(r => r.json())
                .then(data => {
                    const tbody = document.getElementById('positions-body');
                    if (data.count === 0) {
                        tbody.innerHTML = '<tr><td colspan="4" class="empty-state">No open positions</td></tr>';
                        return;
                    }
                    
                    tbody.innerHTML = data.positions.map(pos => {
                        const side = pos.type === 0 ? 'Buy' : (pos.type === 1 ? 'Sell' : '???');
                        return `<tr>
                            <td>${pos.symbol}</td>
                            <td>${side}</td>
                            <td>${pos.volume.toFixed(2)}</td>
                            <td>${pos.sl.toFixed(4)}</td>
                        </tr>`;
                    }).join('');
                });

            fetch('/api/risk')
                .then(r => r.json())
                .then(data => {
                    document.getElementById('risk-percent').textContent = data.risk_percent + '%';
                    document.getElementById('atr-period').textContent = data.atry_period;
                    document.getElementById('min-sl').textContent = data.min_sl_atr_multiplier + '×ATR';
                    document.getElementById('max-slots').textContent = data.max_positions;
                });

            fetch('/api/logs')
                .then(r => r.json())
                .then(data => {
                    const container = document.getElementById('log-container');
                    container.innerHTML = data.logs.map(log => {
                        let cls = 'info';
                        if (log.includes('ERROR') || log.includes('error')) cls = 'error';
                        else if (log.includes('WARNING') || log.includes('warning') || log.includes('blocked')) cls = 'warning';
                        return `<div class="log-line ${cls}">${log}</div>`;
                    }).join('') || '<div class="log-line info">No logs available</div>';
                });
        }

        async function startBot() {
            const btn = document.querySelector('.btn-start');
            btn.disabled = true;
            btn.textContent = 'Starting...';
            
            const res = await fetch('/api/control/start', { method: 'POST' });
            const data = await res.json();
            
            setTimeout(() => {
                btn.disabled = false;
                btn.textContent = '▶ Start Bot';
            }, 1000);
        }

        async function pauseBot() {
            await fetch('/api/control/pause', { method: 'POST' });
        }

        async function resumeBot() {
            await fetch('/api/control/resume', { method: 'POST' });
        }

        async function stopBot() {
            if (confirm('Stop the bot? This will safely disconnect from MT5.')) {
                await fetch('/api/control/stop', { method: 'POST' });
            }
        }

        // Initial load
        updateDashboard();
        
        // Refresh every 2 seconds
        refreshInterval = setInterval(updateDashboard, 2000);
    </script>
</body>
</html>
"""

# ============================================================================
# Main Entry Point
# ============================================================================

# Initialize MT5 on module load so dashboard shows data immediately
_init_ok = initialize_mt5()
if not _init_ok:
    print(f"Warning: MT5 initialization failed: {mt5_state.get('error')}")
else:
    print("MT5 initialized successfully for dashboard")

if __name__ == '__main__':
    import webbrowser
    import time
    import threading
    
    print("=" * 50)
    print("AlienBot Dashboard Server")
    print("=" * 50)
    print("Opening http://localhost:8080 in browser...")
    print("=" * 50)
    
    # Open browser in a separate thread after server starts
    def open_browser():
        time.sleep(1)  # Wait for server to start
        webbrowser.open('http://localhost:8080')
    
    browser_thread = threading.Thread(target=open_browser, daemon=True)
    browser_thread.start()
    
    # Run Flask app
    app.run(host='127.0.0.1', port=8080, debug=False, threaded=True)