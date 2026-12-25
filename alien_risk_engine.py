#!/usr/bin/env python3
"""
alien_risk_engine.py — AlienBot P0 Risk Engine Implementation

Mission: Implement ATR calculation, 1.5x ATR minimum stop-loss enforcement,
and 1% risk-based position sizing respecting broker contract specifications,
volume minimums, maximums, and volume steps.

Deadline / Milestone: December 18, 2026
Core Principle: MAKE IT EXIST FIRST, THEN MAKE IT PERFECT.
"""

import logging
import math
from typing import Optional, Dict, Any, List

logger = logging.getLogger("AlienBot.RiskEngine")


class AlienRiskEngine:
    """
    P0 Risk Engine handling ATR calculations, stop-loss validation (>= 1.5 * ATR),
    and 1% risk-based position sizing.
    """

    def __init__(self, risk_percent: float = 1.0, atr_period: int = 14):
        self.risk_percent = risk_percent
        self.atr_period = atr_period
        logger.info(f"AlienRiskEngine initialized: risk_percent={risk_percent}%, atr_period={atr_period}")

    def calculate_atr(self, candles: List[Dict[str, Any]], period: int = 14) -> Optional[float]:
        """
        Calculate Average True Range (ATR) using Wilder's smoothing method.
        
        Args:
            candles: List of candle dicts with 'high', 'low', 'close' keys, sorted oldest to newest.
            period: ATR calculation period (default 14).
            
        Returns:
            Float ATR value or None if insufficient data.
        """
        if not candles or len(candles) < period + 1:
            logger.warning(f"Insufficient candles for ATR calculation: got {len(candles) if candles else 0}, need at least {period + 1}")
            return None

        try:
            true_ranges = []
            for i in range(1, len(candles)):
                high = candles[i]["high"]
                low = candles[i]["low"]
                prev_close = candles[i - 1]["close"]
                
                tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
                true_ranges.append(tr)

            if len(true_ranges) < period:
                return None

            # Initial ATR is simple moving average of first 'period' true ranges
            atr = sum(true_ranges[:period]) / period

            # Wilder's smoothing for subsequent true ranges
            for i in range(period, len(true_ranges)):
                atr = ((atr * (period - 1)) + true_ranges[i]) / period

            return float(atr)
        except Exception as e:
            logger.error(f"Error calculating ATR: {e}")
            return None

    def validate_stop_loss(
        self,
        entry_price: float,
        stop_loss: float,
        signal_type: str,
        atr: float,
        min_atr_multiplier: float = 1.5
    ) -> Dict[str, Any]:
        """
        Validate stop-loss distance against the required minimum threshold (1.5 * ATR).
        
        Args:
            entry_price: Proposed entry price.
            stop_loss: Proposed stop-loss price.
            signal_type: "buy" or "sell".
            atr: Current Average True Range value.
            min_atr_multiplier: Minimum ATR multiplier (default 1.5).
            
        Returns:
            Dict with 'valid' (bool), 'sl_distance' (float), 'min_required_distance' (float), 'reason' (str).
        """
        if atr <= 0:
            return {"valid": False, "reason": f"Invalid ATR value: {atr}"}

        min_required_distance = atr * min_atr_multiplier
        sl_distance = abs(entry_price - stop_loss)

        # Direction checks
        if signal_type == "buy" and stop_loss >= entry_price:
            return {"valid": False, "reason": "Stop-loss must be below entry price for buy orders"}
        if signal_type == "sell" and stop_loss <= entry_price:
            return {"valid": False, "reason": "Stop-loss must be above entry price for sell orders"}

        if sl_distance < min_required_distance:
            return {
                "valid": False,
                "sl_distance": sl_distance,
                "min_required_distance": min_required_distance,
                "reason": f"Stop-loss distance ({sl_distance:.5f}) is less than minimum required {min_atr_multiplier} x ATR ({min_required_distance:.5f})"
            }

        return {
            "valid": True,
            "sl_distance": sl_distance,
            "min_required_distance": min_required_distance,
            "reason": "Stop-loss distance meets or exceeds minimum ATR threshold"
        }

    def calculate_position_size(
        self,
        account_balance: float,
        entry_price: float,
        stop_loss: float,
        symbol_info: Dict[str, Any],
        risk_percent: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Calculate 1% risk-based position size respecting broker contract specs, min/max volume, and volume steps.
        
        Formula:
            Risk Amount = Account Balance * (Risk Percent / 100)
            Risk Per Lot = SL Distance (in price units) * Contract Size
            Raw Volume = Risk Amount / Risk Per Lot
            
        Args:
            account_balance: Approved account balance reference.
            entry_price: Trade entry price.
            stop_loss: Trade stop-loss price.
            symbol_info: Symbol contract specifications (must include 'trade_contract_size', 
                         'min_market_quantity' / 'volume_min', 'max_market_quantity' / 'volume_max', 
                         'volume_step' or equivalent).
            risk_percent: Risk percentage override (defaults to self.risk_percent).
            
        Returns:
            Dict with 'valid' (bool), 'volume' (float), 'risk_amount' (float), 'risk_per_lot' (float), 'reason' (str).
        """
        r_pct = risk_percent if risk_percent is not None else self.risk_percent

        if account_balance <= 0:
            return {"valid": False, "reason": f"Invalid account balance: {account_balance}"}

        sl_distance = abs(entry_price - stop_loss)
        if sl_distance <= 0:
            return {"valid": False, "reason": "Stop-loss distance must be greater than zero"}

        contract_size = symbol_info.get("trade_contract_size", 100000.0)
        min_vol = symbol_info.get("min_market_quantity", symbol_info.get("volume_min", 0.01))
        max_vol = symbol_info.get("max_market_quantity", symbol_info.get("volume_max", 10.0))
        volume_step = symbol_info.get("volume_step", 0.01)

        # 1. Calculate monetary risk amount
        risk_amount = account_balance * (r_pct / 100.0)

        # 2. Calculate risk per lot (in quote currency / account currency for standard FX pairs)
        risk_per_lot = sl_distance * contract_size
        if risk_per_lot <= 0:
            return {"valid": False, "reason": "Calculated risk per lot is zero or negative"}

        # 3. Calculate raw volume
        raw_volume = risk_amount / risk_per_lot

        # 4. Normalize volume to broker volume step
        if volume_step > 0:
            steps = round(raw_volume / volume_step)
            normalized_volume = steps * volume_step
        else:
            normalized_volume = raw_volume

        # 5. Enforce broker minimum and maximum volume limits
        if normalized_volume < min_vol:
            logger.warning(f"Calculated volume {normalized_volume:.5f} is below broker minimum {min_vol}. Rejecting trade.")
            return {
                "valid": False,
                "volume": 0.0,
                "risk_amount": risk_amount,
                "reason": f"Calculated volume ({normalized_volume:.5f}) below broker minimum ({min_vol})"
            }

        if normalized_volume > max_vol:
            logger.warning(f"Calculated volume {normalized_volume:.5f} exceeds broker maximum {max_vol}. Capping at max volume.")
            normalized_volume = max_vol

        # Final quantization check
        final_volume = round(normalized_volume, 2)

        return {
            "valid": True,
            "volume": final_volume,
            "risk_amount": risk_amount,
            "risk_per_lot": risk_per_lot,
            "raw_volume": raw_volume,
            "reason": "Position size successfully calculated and validated against broker constraints"
        }

    def validate_complete_trade_risk(
        self,
        account_balance: float,
        entry_price: float,
        stop_loss: float,
        signal_type: str,
        candles: List[Dict[str, Any]],
        symbol_info: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Perform comprehensive pre-trade risk validation:
        1. Calculate ATR (14 period default).
        2. Validate Stop-Loss >= 1.5 * ATR.
        3. Calculate 1% Risk-Based Position Size respecting broker volume constraints.
        
        Returns:
            Dict with 'valid' (bool), 'volume' (float), 'atr' (float), 'sl_validation' (dict),
            'sizing_validation' (dict), 'reason' (str).
        """
        # 1. Calculate ATR
        atr = self.calculate_atr(candles, self.atr_period)
        if atr is None:
            return {
                "valid": False,
                "reason": "Failed to calculate ATR from market candles — trade blocked"
            }

        # 2. Validate Stop-Loss against 1.5 * ATR
        sl_val = self.validate_stop_loss(entry_price, stop_loss, signal_type, atr, min_atr_multiplier=1.5)
        if not sl_val["valid"]:
            return {
                "valid": False,
                "atr": atr,
                "sl_validation": sl_val,
                "reason": f"Stop-loss validation failed: {sl_val['reason']}"
            }

        # 3. Calculate 1% Risk-Based Position Size
        sizing_val = self.calculate_position_size(account_balance, entry_price, stop_loss, symbol_info, self.risk_percent)
        if not sizing_val["valid"]:
            return {
                "valid": False,
                "atr": atr,
                "sl_validation": sl_val,
                "sizing_validation": sizing_val,
                "reason": f"Position sizing failed: {sizing_val['reason']}"
            }

        return {
            "valid": True,
            "volume": sizing_val["volume"],
            "atr": atr,
            "risk_amount": sizing_val["risk_amount"],
            "sl_validation": sl_val,
            "sizing_validation": sizing_val,
            "reason": "All P0 risk engine validations passed successfully"
        }
