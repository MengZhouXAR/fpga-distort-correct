"""离线批量评估：python batch.py ../ph --output reports/all.csv"""
import argparse
import csv
from pathlib import Path
from metrics import analyze, read_image


def run(folder, output, pattern=(11, 8), tolerance=1.):
    paths = sorted(p for p in Path(folder).rglob('*') if p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.bmp'})
    records = []
    for path in paths:
        try:
            result, _ = analyze(read_image(path), pattern, tolerance)
            records.append(dict(file=str(path), group=path.parent.name, error='', **result))
        except Exception as exc:
            records.append(dict(file=str(path), group=path.parent.name, error=str(exc)))
    if not records:
        raise ValueError('目录中没有图像')
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for record in records for k in record))
    with open(output, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)
    return records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder')
    parser.add_argument('--output', default='reports/batch.csv')
    parser.add_argument('--cols', type=int, default=11)
    parser.add_argument('--rows', type=int, default=8)
    parser.add_argument('--tolerance', type=float, default=1.)
    args = parser.parse_args()
    records = run(args.folder, args.output, (args.cols, args.rows), args.tolerance)
    print(f"Images: {len(records)}, detected: {sum(r.get('detected', False) for r in records)}")
