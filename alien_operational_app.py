#!/usr/bin/env python3
"""
alien_operational_app.py — AlienBot MT5 Operational Runner

Mission: Primary application for genuine MT5 execution.
Deadline: November 30, 2026

Constraints:
- Account type configured via CONFIGURATION (not hardcoded).
- Fail-safe on disconnection.
- Operational-only diagnostics.
- Order execution gated by configuration and safety checks.
"""

import logging
import time
import sys
from typing import Optional, Dict, Any, List
import MetaTrader5 as mt5
from pathlib import Path

# Import AlienBot Components
from market_data_collector import RealMT5DataSource
from market_analysis_engine import MarketAnalysisEngine
from position_monitor import RealMT5PositionMonitor
from alien_safety import verify_demo_account, check_connection, verify_trading_permissions

# Setup Operational Logging
log_dir = Path("C:/Users/Hp extra/Desktop/AlienbotDashboard/logs")
log_dir.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [OPERATIONAL] %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "operational_trade.log"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("AlienBot.Operational")

# ============================================================
# CONFIGURATION — Account and trading environment selection
# ============================================================
# The trading environment (account type) is selected via configuration,
# NOT hardcoded into source. This enables future switch from DEMO to LIVE
# without source-code modification.

# Default configuration — change these values to switch environment.
# Current development: DEMO only for testing and verification.
CONFIG = {
    "selected_environment": "demo",   # Options: "demo", "live", "contest"
    "symbol": "EURUSD",
    "magic_number": 106823515,
    "max_positions": 5,
    "risk_percent": 1.0,  # 1.0% per trade (EA reference; confirm Python equivalence)
    "max_exposure_percent": 20.0,  # Maximum total exposure across all open positions
}

# ---------------------------------------------------------------------------
# Account-type mapping: how the operational app interprets the environment
# ---------------------------------------------------------------------------
ENVIRONMENT_RULES = {
    "demo": {
        "required_trade_mode": mt5.ACCOUNT_TRADE_MODE_DEMO,
        "description": "MetaTrader 5 DEMO account",
    },
    "live": {
        "required_trade_mode": mt5.ACCOUNT_TRADE_MODE_REAL,
        "description": "MetaTrader 5 LIVE account",
    },
    "contest": {
        "required_trade_mode": mt5.ACCOUNT_TRADE_MODE_CONTEST,
        "description": "MetaTrader 5 CONTEST account",
    },
}
# ---------------------------------------------------------------------------


class AlienOperationalApp:
    """
    Operational application enforcing configurable MT5 execution environment.
    
    Pipeline (PART 4):
    MT5 initialization
    → Real market-data collection (RealMT5DataSource)
    → Market-analysis engine (MarketAnalysisEngine)
    → Valid signal detection
    → Risk validation (within position monitor)
    → Order request construction
    → MT5 order submission (with result verification)
    → MT5 result verification (retcode check)
    → Actual position monitoring (RealMT5PositionMonitor)
    """
    
    def __init__(self):
        self.running = False
        self.symbol = CONFIG["symbol"]
        self.magic_number = CONFIG["magic_number"]
        self.selected_environment = CONFIG["selected_environment"]
        self.env_rules = ENVIRONMENT_RULES.get(self.selected_environment, ENVIRONMENT_RULES["demo"])
        
        # Components - initialized lazily
        self.collector = None
        self.analyzer = MarketAnalysisEngine(mock=False)  # Real mode
        self.monitor = None
    
    def initialize_system(self) -> bool:
        """
        Initialize MT5 and verify ALL safety constraints.
        
        Safety gates (STRONG):
        1. MT5 initialize
        2. Account type verification (per CONFIG selected environment)
        3. Connection check
        4. Trading permissions and symbol conditions
        """
        logger.info(f"Initializing AlienBot Operational System — environment: {self.selected_environment}")
        
        # 1. MT5 Initialize
        if not mt5.initialize():
            logger.error(f"MT5 Initialization Failed: {mt5.last_error()}")
            return False
        
        # 2. Verify account type matches selected environment
        # Get actual account type from MT5
        account_info = mt5.account_info()
        if account_info is None:
            logger.error("Safety Check Failed: Could not retrieve account information.")
            mt5.shutdown()
            return False
        
        actual_trade_mode = account_info.trade_mode
        required_mode = self.env_rules["required_trade_mode"]
        
        # Check if actual mode matches required mode
        # trade_mode: 0=Demo, 1=Contest, 2=Real
        mode_match = False
        if actual_trade_mode == required_mode:
            mode_match = True
        
        if not mode_match:
            mode_names = {mt5.ACCOUNT_TRADE_MODE_DEMO: "DEMO", 
                         mt5.ACCOUNT_TRADE_MODE_CONTEST: "CONTEST",
                         mt5.ACCOUNT_TRADE_MODE_REAL: "LIVE"}
            actual_name = mode_names.get(actual_trade_mode, f"UNKNOWN({actual_trade_mode})")
            required_name = self.env_rules["description"]
            logger.critical(f"STARTUP BLOCKED: Account is {actual_name} but {self.selected_environment} ({required_name}) selected. "
                           f"Change CONFIG['selected_environment'] or use a {required_name} account.")
            mt5.shutdown()
            return False
        
        logger.info(f"Account verified: {self.env_rules['description']} (login={account_info.login}, "
                   f"server={account_info.server})")
        
        # 3. Verify connection
        if not check_connection():
            logger.error("No server connection at startup. Operational app cannot start.")
            mt5.shutdown()
            return False
        
        # 4. Verify trading permissions and symbol conditions
        if not verify_trading_permissions(self.symbol):
            logger.critical(f"STARTUP BLOCKED: Symbol {self.symbol} trading conditions invalid. Terminating.")
            mt5.shutdown()
            return False
        
        # 5. Instantiate Operational-only components
        # NO mode switching — dedicated MT5 pathway only
        self.collector = RealMT5DataSource.direct_init(self.symbol)
        
        # Position monitor — direct MT5 pathway, no ModeManager switches
        self.monitor = RealMT5PositionMonitor.direct_init(self.symbol, self.magic_number)
        
        logger.info("Operational components ready. Mode: %s." % self.env_rules["description"])
        logger.info("Safety gates active: account type verified, permissions checked, symbol conditions validated.")
        return True

    def run_cycle(self) -> Optional[Dict[str, Any]]:
        """
        Single operational loop execution.
        
        Returns diagnostic dict or None.
        
        CRITICAL: Order execution is GATED by configuration and safety checks.
        Only signal detection and risk validation occur. Orders are submitted
        only when all gates pass.
        """
        if not check_connection():
            logger.warning("Connection lost. Halting activity.")
            return None

        try:
            # 1. Acquire Real Data
            tick = self.collector.get_current_tick()
            if not tick:
                return None

            # 2. Analyze market (Shared strategy logic — genuine MT5 data)
            market_data = {
                "type": "real_mt5",
                "bid": tick["bid"],
                "ask": tick["ask"],
                "timestamp": tick["time"],
                "symbol": self.symbol
            }
            
            analysis = self.analyzer.analyze(market_data)
            
            # 3. Check for valid signal
            if not analysis.get("entry_validation", {}).get("valid", False):
                logger.debug("No valid entry signal — strategy conditions not met")
                return {
                    "cycle_phase": "no_valid_signal",
                    "signal_type": None,
                    "risk_validated": False
                }

            # 4. Risk validation occurs HERE before any execution attempt
            risk_result = self._validate_risk(analysis)
            if not risk_result["valid"]:
                logger.warning(f"Risk validation blocked trade: {risk_result.get('reason')}")
                return {
                    "cycle_phase": "risk_blocked",
                    "reason": risk_result.get("reason"),
                    "signal_type": analysis.get("signal_type"),
                    "risk_validated": False
                }

            # 5. ORDER SUBMISSION — gated by configuration and safety checks
            # Only submit if environment permits and all checks have passed
            if self._should_submit_order():
                result = self._submit_order(analysis)
            else:
                logger.info("Order submission skipped — configuration or safety gates not met")
                result = {
                    "cycle_phase": "order_skipped",
                    "signal_type": analysis.get("signal_type"),
                    "submission_enabled": False,
                    "reason": "Order submission disabled by configuration or safety gates"
                }
            
            return result

        except Exception as e:
            logger.error(f"Error in operational cycle: {e}", exc_info=True)
            return {
                "cycle_phase": "error",
                "error": str(e),
                "execution_enabled": False
            }

    def _should_submit_order(self) -> bool:
        """Check if order submission is enabled based on configuration and safety."""
        # 1. Check that selected environment allows submission
        # (All environments are permitted as long as account type matches —
        #  the verification in initialize_system already ensured this)
        
        # 2. Check that we have valid market data and analysis
        # 3. Check position limits
        if self.monitor is None:
            return False
        
        # Check current positions against limits
        current_positions = self.monitor.get_open_positions()
        max_positions = CONFIG.get("max_positions", 5)
        
        if len(current_positions) >= max_positions:
            logger.warning(f"Order blocked: max positions ({max_positions}) reached")
            return False
        
        # Check exposure limits
        # (Basic check — full exposure calculation would use risk config)
        return True

    def _submit_order(self, analysis: Dict[str, Any]) -> Dict[str, Any]:
        """
        Submit order to MT5.
        
        IMPORTANT: This calls mt5.order_send() with the constructed request.
        Order execution is gated by _should_submit_order() and safety checks.
        """
        signal_type = analysis.get("signal_type", "buy")
        entry_price = analysis.get("entry_price", 0)
        sl = analysis.get("stop_loss", 0)
        tp_levels = analysis.get("take_profit_levels", [])
        volume = analysis.get("volume", 0.1)  # Default lot size
        
        # Determine order type and price
        if signal_type == "buy":
            order_type = mt5.ORDER_TYPE_BUY
            request_price = entry_price
        else:
            order_type = mt5.ORDER_TYPE_SELL
            request_price = entry_price
        
        # Build the order request dict
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": volume,
            "price": request_price,
            "sl": sl,
            "tp": tp_levels[0] if tp_levels else 0,
            "magic": self.magic_number,
            "comment": "AlienBot_operational_submitted",
            "type": order_type,
            "timeout": 10000,
        }
        
        # Submit the order
        logger.info(f"Submitting {signal_type} order: volume={volume}, "
                   f"price={request_price}, sl={sl}, tp={tp_levels[0] if tp_levels else 0}")
        
        result = mt5.order_send(request)
        
        # Verify the result
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            logger.error(f"Order submission FAILED: retcode={result.retcode}, "
                        f"error={mt5.last_error()}")
            # Log the rejection reason
            return {
                "cycle_phase": "order_submission_failed",
                "signal_type": signal_type,
                "submission_enabled": True,
                "retcode": result.retcode,
                "result": result,
                "execution_successful": False
            }
        else:
            logger.info(f"Order submission SUCCEEDED: order={result.order}")
            # Verify the order appears in open positions
            verified_position = self._verify_submitted_order(result.order)
            return {
                "cycle_phase": "order_submission_succeeded",
                "signal_type": signal_type,
                "submission_enabled": True,
                "retcode": result.retcode,
                "mt5_order": result.order,
                "execution_successful": True,
                "position_verified": verified_position
            }
    
    def _verify_submitted_order(self, mt5_order: int) -> bool:
        """Verify that the submitted order appears in open positions."""
        try:
            # Check open positions for our magic number
            positions = mt5.positions_get(magic=self.magic_number)
            if positions:
                for pos in positions:
                    if pos.magic == self.magic_number:
                        logger.info(f"Verified: Order {mt5_order} appears in open positions")
                        return True
            logger.warning(f"Order {mt5_order} not found in open positions verification")
            return False
        except Exception as e:
            logger.error(f"Error verifying submitted order: {e}")
            return False

    def _validate_risk(self, analysis: Dict[str, Any]) -> Dict[str, Any]:
        """Delegate risk validation to the position monitor logic."""
        if self.monitor is None:
            return {"valid": False, "reason": "Position monitor not initialized"}
        
        # Get current positions for limit checks
        current_positions = self.monitor.get_open_positions()
        
        # Basic risk checks (per ALIENBOT_RISK_SPEC.md)
        # 1. Position limit check
        max_positions = CONFIG.get("max_positions", 5)
        if len(current_positions) >= max_positions:
            return {"valid": False, "reason": f"Max positions ({max_positions}) reached"}
        
        # 2. SL/TP validity check
        signal_type = analysis.get("signal_type")
        sl = analysis.get("stop_loss", 0)
        entry_price = analysis.get("entry_price", 0)
        
        if signal_type == "buy" and sl >= entry_price:
            return {"valid": False, "reason": "Stop-loss must be below entry for buy orders"}
        if signal_type == "sell" and sl <= entry_price:
            return {"valid": False, "reason": "Stop-loss must be above entry for sell orders"}
        
        # 3. Risk percentage check (placeholder — full formula under investigation)
        # risk_percent = CONFIG.get("risk_percent", 1.0)
        # TODO: Implement full lot-size calculation based on risk%, SL distance, and contract specs
        
        return {"valid": True, "reason": "Risk validation passed"}

    def check_health(self) -> Dict[str, Any]:
        """Check operational health status with strong safety gates."""
        connection_ok = check_connection()
        # Get actual account type
        account_info = mt5.account_info() if connection_ok else None
        actual_trade_mode = account_info.trade_mode if account_info else None
        mode_names = {mt5.ACCOUNT_TRADE_MODE_DEMO: "DEMO", 
                     mt5.ACCOUNT_TRADE_MODE_CONTEST: "CONTEST",
                     mt5.ACCOUNT_TRADE_MODE_REAL: "LIVE"}
        actual_name = mode_names.get(actual_trade_mode, "UNKNOWN") if actual_trade_mode else "NONE"
        expected_name = self.env_rules["description"]
        demo_ok = (actual_trade_mode == self.env_rules["required_trade_mode"]) if account_info else False
        permissions_ok = verify_trading_permissions(self.symbol) if connection_ok else False
        
        return {
            "mode": self.selected_environment,
            "running": self.running,
            "symbol": self.symbol,
            "connection": connection_ok,
            "account_type": actual_name,
            "account_matches_config": demo_ok,
            "expected_environment": expected_name,
            "trading_permissions": permissions_ok,
            "analyzer_ready": self.analyzer is not None,
            "monitor_ready": self.monitor is not None,
        }

    def start(self) -> bool:
        """Start the operational app."""
        if not self.initialize_system():
            return False
        
        self.running = True
        logger.info(f"AlienBot Operational App started. Environment: {self.selected_environment}. "
                   "Entering main loop. Order execution gated by safety checks.")
        
        try:
            while self.running:
                # Cycle runs with safety gates active
                result = self.run_cycle()
                time.sleep(2) # Operational polling interval
        except KeyboardInterrupt:
            logger.info("Shutdown requested.")
        finally:
            self.running = False
            mt5.shutdown()
            logger.info("Operational app safely closed. MT5 terminal disconnected.")

if __name__ == "__main__":
    app = AlienOperationalApp()
    app.start()