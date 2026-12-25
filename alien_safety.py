#!/usr/bin/env python3
"""
alien_safety.py — Operational Safety and Account Verification

Mission: Enforce MT5 Demo-only execution constraints.
"""

import logging
import MetaTrader5 as mt5

logger = logging.getLogger("AlienBot.Safety")

def verify_demo_account() -> bool:
    """
    Independently verify that the connected MT5 account is a DEMO account.
    Returns True only if confirmed DEMO.
    """
    account_info = mt5.account_info()
    
    if account_info is None:
        logger.error("Safety Check Failed: Could not retrieve account information.")
        return False

    # trade_mode 0 = Demo, 1 = Contest, 2 = Real
    # We use explicit constants for clarity
    if account_info.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO:
        logger.info(f"Safety Verified: Connected to DEMO account ({account_info.login}).")
        return True
    
    if account_info.trade_mode == mt5.ACCOUNT_TRADE_MODE_REAL:
        logger.critical("SAFETY BREACH: ATTEMPTED EXECUTION ON LIVE ACCOUNT. TERMINATING.")
    else:
        logger.error(f"Safety Check Failed: Account type {account_info.trade_mode} is not authorized.")
        
    return False

def check_connection() -> bool:
    """Check if MT5 terminal is connected and terminal is synced."""
    terminal_info = mt5.terminal_info()
    if terminal_info is None:
        return False
        
    if not terminal_info.connected:
        logger.warning("MT5 Terminal is not connected to the server.")
        return False
        
    return True

def verify_trading_permissions(symbol: str) -> bool:
    """
    Verify that the given symbol has valid trading permissions and conditions.
    
    Checks:
    - Symbol is visible and tradable
    - Trade is allowed (not readonly)
    - Symbol trade mode is enabled
    
    Args:
        symbol: Trading symbol to verify
        
    Returns:
        True if trading permissions are valid, False otherwise.
    """
    # Check symbol exists and is visible
    symbol_info = mt5.symbol_info(symbol)
    if symbol_info is None:
        logger.error(f"Safety Check: Symbol {symbol} not found.")
        return False
    
    # Check if symbol is visible in Market Watch
    if not symbol_info.visible:
        # Try to enable it
        if not mt5.symbol_select(symbol, True):
            logger.error(f"Safety Check: Could not enable symbol {symbol} in Market Watch.")
            return False
    
    # Check trade allowed
    trade_allowed = getattr(symbol_info, 'trade_allowed', getattr(symbol_info, 'trade_mode', 0) != 0)
    if not trade_allowed:
        logger.warning(f"Safety Check: Trading disabled for symbol {symbol}.")
        return False
    
    # Check trade modes available
    if getattr(symbol_info, 'volume_min', None) is None:
        logger.warning(f"Safety Check: No volume information for {symbol}.")
        return False
    
    logger.info(f"Safety Verified: Symbol {symbol} trading permissions OK.")
    return True
