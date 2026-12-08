# Bengaluru civic complaint training data

Each row is one grievance filed through Bengaluru's Sahaaya system. The full export covers all available categories with a valid complaint ID and filing date.

| File | Contents |
|---|---|
| `bengaluru_complaints.csv.gz` | Complete filtered archive plus new municipal records, readable directly with Python's `gzip.open` or `pandas.read_csv` |

The columns are the public complaint ID, local filing date, zone, ward, reporting channel, category and subcategory. The export excludes names, phone numbers, addresses and free-text descriptions. A blank field means the source did not provide a value. Ward boundaries, names and reporting channels can change over time.

## Using the data for ML

For example, to forecast streetlight complaints, count rows with subcategory `Street Light Not Working` by ward and week. Use counts from completed weeks as inputs and the following week's count as the target. Use the full history, split by filing date and leave the most recent incomplete week out of evaluation. To predict complaint category from intake fields, exclude both the ID and subcategory from the inputs. Report volume reflects use of the complaint system. These records do not establish crime rates, facility availability, actual outages or street-level route safety.

## Sources and updates

The historical records come from [Vonter's BBMP citizen grievance archive](https://github.com/Vonter/bbmp-citizen-grievances), compiled from Bengaluru Smart City Limited and BBMP Sahaaya. The newest records come from the [Karnataka Mahiti Kanaja BBMP API](https://mahitikanaja.karnataka.gov.in/Bbmp/api/Bbmp/Bbmp). Each refresh downloads the archive and queries the municipal API from the last archived filing date through the current date in India. Overlapping IDs are counted once. The published archive supplies historical intake fields for overlapping records. Filing dates outside 2020 through the requested as-of date are excluded. A refresh is a point-in-time fetch, and records can appear later in the source.

Run from the project root:

```powershell
python scripts/refresh_bengaluru_training.py
```

On refresh the script prints the coverage dates, unique row count, overlap count and newly added municipal records. The source code is in [refresh_bengaluru_training.py](../../scripts/refresh_bengaluru_training.py).

The historical database is attributed to BBMP and Vonter and published under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Some individual contents are copyright BBMP. The upstream [data dictionary](https://github.com/Vonter/bbmp-citizen-grievances/blob/main/DATA.md) describes its fields.
