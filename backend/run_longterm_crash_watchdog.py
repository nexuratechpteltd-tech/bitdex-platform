"""
BITDEX Independent Long-Term Market Crash Watchdog Daemon Entry Point (Option C)
================================================================================
Supervised by PM2: bitdex-longterm-protection-watchdog-staging
Monitors staging DEMO account 17000694512 continuously.
"""

import asyncio
import json
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone

# Path configuration
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.services.saas_db import get_db_connection
from app.services.brokers.execution_router import CentralExecutionRouter
from app.services.brokers.shared_risk_manager import SharedCentralRiskManager
from app.services.longterm_crash_watchdog import LongTermCrashWatchdog

LOG_DIR = os.path.join(BACKEND_DIR, "data", "logs")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "longterm_crash_watchdog.log")
HEARTBEAT_FILE = os.path.join(BACKEND_DIR, "data", "longterm_crash_watchdog_heartbeat.json")

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [LT_CRASH_WATCHDOG:%(process)d] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("bitdex.longterm_crash_watchdog_daemon")

TARGET_USER_ID = "USR-ADM-B022F490"
TARGET_ACCOUNT_ID = "17000694512"
CYCLE_INTERVAL_SECONDS = 12.0

running = True


def handle_shutdown(signum, frame):
    global running
    logger.info(f"Shutdown signal ({signum}) received. Terminating LongTermCrashWatchdog cleanly...")
    running = False


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def write_heartbeat(
    positions_monitored: int,
    healthy_count: int,
    alerts_raised: int,
    actions_executed: int,
    positions_detail: list,
    status: str = "ACTIVE"
):
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    srm = SharedCentralRiskManager()
    exp_locked, exp_lock_reason = srm.is_experiment_locked()
    is_paused_lt, pause_reason = srm.is_trading_paused("LONG_TERM")
    is_paused_sc, _ = srm.is_trading_paused("TRACK_1_SCALPING")
    if exp_locked:
        is_paused_lt = True
        is_paused_sc = True
        pause_reason = exp_lock_reason

    payload = {
        "status": status,
        "pid": os.getpid(),
        "service_name": "bitdex-longterm-protection-watchdog-staging",
        "last_heartbeat": now_iso,
        "account_id": TARGET_ACCOUNT_ID,
        "environment": "DEMO",
        "operator_paused": is_paused_lt,
        "pause_reason": pause_reason,
        "positions_monitored": positions_monitored,
        "healthy_count": healthy_count,
        "alerts_raised": alerts_raised,
        "actions_executed": actions_executed,
        "positions": [
            {
                "ticket": p.get("ticket"),
                "symbol": p.get("symbol"),
                "strategy_track": p.get("strategy_track", "LONGTERM_D1_H4_H1"),
                "direction": p.get("direction"),
                "volume": p.get("volume"),
                "open_price": p.get("open_price"),
                "is_healthy": p.get("is_healthy"),
                "trigger_detected": p.get("trigger_detected"),
                "details": p.get("details", {})
            }
            for p in positions_detail
        ],
        "operational_mode": "OPTION_C_EMERGENCY_PROTECTION",
        "experiment_lock_authorized": (not exp_locked),
        "new_trading_entries_permitted": (not exp_locked and not is_paused_lt),
        "scalping_engine_permitted": (not exp_locked and not is_paused_sc),
    }
    try:
        temp_file = f"{HEARTBEAT_FILE}.tmp"
        with open(temp_file, "w") as f:
            json.dump(payload, f, indent=2)
        os.replace(temp_file, HEARTBEAT_FILE)
    except Exception as e:
        logger.error(f"Failed to write heartbeat file: {e}")


async def main():
    logger.info("=" * 80)
    logger.info("BITDEX INDEPENDENT LONG-TERM CRASH WATCHDOG DAEMON STARTING")
    logger.info(f"Target Account: {TARGET_ACCOUNT_ID} (DEMO ONLY)")
    logger.info("=" * 80)

    conn = get_db_connection()
    watchdog = LongTermCrashWatchdog(db_conn=conn)
    watchdog.ensure_audit_table()

    # Preflight verification
    try:
        adapter, ctx, doc = CentralExecutionRouter.resolve_adapter_for_customer(conn, TARGET_USER_ID, TARGET_ACCOUNT_ID)
        watchdog.verify_account_security(TARGET_ACCOUNT_ID, adapter.environment, user_id=TARGET_USER_ID)
        logger.info(f"Verified connection: {adapter.broker_name} {adapter.server_name} ({adapter.environment})")
    except Exception as e:
        logger.critical(f"FATAL PREFLIGHT ERROR: {e}")
        write_heartbeat(0, 0, 1, 0, [], status="ERROR_PREFLIGHT_FAILED")
        return

    logger.info("Watchdog entering continuous monitoring loop (Interval: 3.0s)...")

    while running:
        try:
            cycle_res = await watchdog.run_reconciliation_cycle(adapter, TARGET_ACCOUNT_ID, simulate=False)
            
            write_heartbeat(
                positions_monitored=cycle_res.get("positions_monitored", 0),
                healthy_count=cycle_res.get("healthy_count", 0),
                alerts_raised=cycle_res.get("alerts_raised", 0),
                actions_executed=cycle_res.get("actions_executed", 0),
                positions_detail=cycle_res.get("positions_detail", []),
                status="ACTIVE"
            )
        except Exception as e:
            logger.error(f"Unhandled exception during watchdog cycle: {e}", exc_info=True)
            write_heartbeat(0, 0, 1, 0, [], status="DEGRADED")

        # Sleep with sub-second polling for responsive shutdown
        for _ in range(int(CYCLE_INTERVAL_SECONDS * 10)):
            if not running:
                break
            await asyncio.sleep(0.1)

    logger.info("Watchdog cleanly exiting loop. Marking heartbeat STOPPED...")
    write_heartbeat(0, 0, 0, 0, [], status="STOPPED")
    if conn:
        conn.close()
    logger.info("LongTermCrashWatchdog shutdown complete.")


if __name__ == "__main__":
    asyncio.run(main())
