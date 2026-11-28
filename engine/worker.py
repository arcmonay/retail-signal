import argparse
import logging
import time

from sqlalchemy.orm import Session

from engine.alerts import dispatch
from engine.config import load_dotenv
from engine.connectors import collect_bestbuy, collect_homedepot, refresh_ebay
from engine.db import get_engine, init_db
from engine.service import log_run, score_offer, utcnow
from engine.settings import read_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("retail-signal")


def run_once() -> dict:
    load_dotenv()
    init_db()
    summaries = []
    touched: list[str] = []
    with Session(get_engine()) as session:
        for retailer_id, collector in (
            ("homedepot_ca", collect_homedepot),
            ("bestbuy_us", collect_bestbuy),
        ):
            started = utcnow()
            try:
                with session.begin_nested():
                    status, message, count, offer_ids = collector(session)
            except Exception as exc:
                log.exception("connector %s failed", retailer_id)
                status, message, count, offer_ids = "error", str(exc), 0, []
            log_run(session, retailer_id, started, status, message, count)
            summaries.append(
                {"retailer_id": retailer_id, "status": status, "message": message, "observations": count}
            )
            touched.extend(offer_ids)
        try:
            with session.begin_nested():
                ebay_message, ebay_offers = refresh_ebay(session)
        except Exception as exc:
            log.exception("ebay refresh failed")
            ebay_message, ebay_offers = str(exc), []
        log_run(session, "ebay_ca", utcnow(), "ok", ebay_message, 0)
        summaries.append({"retailer_id": "ebay_ca", "status": "ok", "message": ebay_message, "observations": 0})
        opportunity_ids = []
        for offer_id in list(dict.fromkeys([*touched, *ebay_offers])):
            opportunity_id = score_offer(session, offer_id)
            if opportunity_id:
                opportunity_ids.append(opportunity_id)
        alert_counts = dispatch(session, opportunity_ids)
        session.commit()
    log.info("run complete %s", summaries)
    return {"connectors": summaries, "alerts": alert_counts}


def loop() -> None:
    while True:
        try:
            run_once()
        except Exception:
            log.exception("monitor run failed")
        interval = 3600
        try:
            with Session(get_engine()) as session:
                interval = int(read_settings(session)["poll_interval_seconds"])
        except Exception:
            log.exception("could not read poll interval")
        time.sleep(max(30, interval))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one Retail Signal collection pass, or keep running.")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    if args.loop:
        loop()
    else:
        result = run_once()
        print(result)


if __name__ == "__main__":
    main()
