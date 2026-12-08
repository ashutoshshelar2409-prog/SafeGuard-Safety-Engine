"""Build the full BBMP grievance export for local model training."""

import argparse
import csv
import gzip
import json
import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen


ARCHIVE = "https://raw.githubusercontent.com/Vonter/bbmp-citizen-grievances/main/data/citizen-grievances.csv.gz"
API = "https://mahitikanaja.karnataka.gov.in/Bbmp/api/Bbmp/Bbmp"
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "training"
COLUMNS = ("complaint_id", "filed_date", "zone", "ward", "channel", "category", "subcategory")


def municipal_rows(start, end):
    while start <= end:
        last = min(start + timedelta(days=6), end)
        payload = {"FromDate": start.strftime("%d/%m/%Y"), "ToDate": last.strftime("%d/%m/%Y"),
                   "ServiceID": 4338, "DepartmentID": 2091, "ReqType": "Sahaya"}
        request = Request(API, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=90) as response:
            body = json.load(response)
        records = body["ResponseBody"]["ReportEntity"]
        if not isinstance(records, list):
            raise ValueError("Unexpected municipal response")
        yield from records
        start = last + timedelta(days=1)


def build(args, temp):
    archive = args.archive or temp / "source.gz"
    if not args.archive:
        with urlopen(ARCHIVE, timeout=180) as response, archive.open("wb") as dest:
            shutil.copyfileobj(response, dest)
    seen = set()
    invalid = duplicates = live_added = 0
    archive_max = ""
    first_day = args.as_of.isoformat()
    last_day = ""
    full_path = temp / "bengaluru_complaints.csv.gz"
    with gzip.open(full_path, "wt", compresslevel=5, newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(COLUMNS)

        def add(row):
            nonlocal invalid, duplicates, first_day, last_day
            row = tuple(str(value or "").strip() for value in row)
            key, day = row[:2]
            try:
                parsed = date.fromisoformat(day)
                if not key.isdecimal() or not date(2020, 1, 1) <= parsed <= args.as_of:
                    raise ValueError
            except ValueError:
                invalid += 1
                return False
            record_id = int(key)
            if record_id in seen:
                duplicates += 1
                return False
            seen.add(record_id)
            first_day = min(first_day, day)
            last_day = max(last_day, day)
            writer.writerow(row)
            return True

        with gzip.open(archive, "rt", encoding="utf-8-sig", newline="") as stream:
            for entry in csv.DictReader(stream):
                day = entry["Grievance Date"][:10]
                if add((entry["Complaint ID"], day, entry["Zone Name"], entry["Ward Name"],
                        entry["Grievance Mode"], entry["Category"], entry["Sub Category"])):
                    archive_max = max(archive_max, day)
        if args.live_json:
            records = json.loads(args.live_json.read_text(encoding="utf-8-sig"))
        else:
            records = municipal_rows(date.fromisoformat(archive_max), args.as_of)
        for entry in records:
            day = datetime.strptime(entry["Date"], "%d/%m/%Y").date().isoformat()
            ward = str(entry["WardName_Number"] or "").strip()
            name, sep, number = ward.rpartition("/")
            if sep and number.isdecimal():
                ward = name
            live_added += add((entry["Grievance_Number"], day, entry["ZoneName"], ward,
                               entry["Grievance_Mode"], entry["Category"], entry["Subcategory"]))
    full_path.replace(OUTPUT / full_path.name)
    print(f"{len(seen):,} unique complaints ({first_day} to {last_day}), "
          f"{live_added:,} additional municipal API rows, {duplicates:,} duplicate IDs, "
          f"{invalid:,} invalid IDs or filing dates.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Reuse a downloaded archive")
    parser.add_argument("--live-json", type=Path, help="Reuse a municipal ReportEntity list")
    india = timezone(timedelta(hours=5, minutes=30))
    parser.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(india).date())
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as folder:
        build(args, Path(folder))
