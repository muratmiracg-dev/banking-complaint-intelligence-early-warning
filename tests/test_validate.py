"""Artifact validation must fail loudly, including under python -O."""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from complaint_intelligence.validate import ArtifactValidationError, validate_artifacts

ROOT = Path(__file__).resolve().parent.parent


class ArtifactValidationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for folder in ('artifacts', 'web'):
            shutil.copytree(ROOT/folder, self.root/folder)

    def tearDown(self):
        self._tmp.cleanup()

    def edit_report(self, change):
        path = self.root/'artifacts/report.json'
        report = json.loads(path.read_text())
        change(report)
        path.write_text(json.dumps(report))

    def test_committed_copy_passes(self):
        self.assertTrue(validate_artifacts(self.root))

    def test_inconsistent_counts_are_rejected(self):
        self.edit_report(lambda r: r['summary'].__setitem__('complaints', r['summary']['complaints'] + 1))
        with self.assertRaisesRegex(ArtifactValidationError, 'Weekly count mismatch'):
            validate_artifacts(self.root)

    def test_leaked_narrative_is_rejected(self):
        self.edit_report(lambda r: r['records'][0].__setitem__('narrative', 'raw text'))
        with self.assertRaisesRegex(ArtifactValidationError, 'narrative leaked'):
            validate_artifacts(self.root)

    def test_series_statistic_not_matching_its_counts_is_rejected(self):
        def change(report):
            row = next(r for r in report['series'] if r['week'] >= '2024-09-02')
            row['p'] = row['p'] / 10
        self.edit_report(change)
        with self.assertRaisesRegex(ArtifactValidationError, 'statistics do not match its published counts'):
            validate_artifacts(self.root)

    def test_edited_count_that_no_longer_reconciles_is_rejected(self):
        self.edit_report(lambda r: r['series'][40].__setitem__('observed', r['series'][40]['observed'] + 3))
        with self.assertRaisesRegex(ArtifactValidationError, 'do not reconcile with the matrix'):
            validate_artifacts(self.root)

    def test_missing_qualifying_alert_is_rejected(self):
        def drop_last_alert(report):
            dropped = report['alerts'].pop()
            report['summary']['alerts'] -= 1
            for row in report['series']:
                if (row['week'], row['product'], row['issue']) == (
                        dropped['week'], dropped['product'], dropped['issue']):
                    row['alert'] = False
        self.edit_report(drop_last_alert)
        with self.assertRaisesRegex(ArtifactValidationError, 'alert flag is not reproducible'):
            validate_artifacts(self.root)

    def test_stale_browser_copy_is_rejected(self):
        (self.root/'web/data.js').write_text('window.REPORT = {};\n')
        with self.assertRaisesRegex(ArtifactValidationError, 'data.js stale'):
            validate_artifacts(self.root)

    def edit_csv(self, name, change):
        path = self.root/'artifacts'/name
        with open(path, newline='', encoding='utf-8') as handle:
            rows = list(csv.DictReader(handle))
        fields = list(rows[0])
        rows = change(rows)
        with open(path, 'w', newline='', encoding='utf-8') as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_committed_csv_rewrite_still_passes(self):
        # Guards the helper below: re-serialising the CSVs alone changes nothing.
        for name in ('weekly_counts.csv', 'alerts.csv', 'predictions.csv'):
            self.edit_csv(name, lambda rows: rows)
        self.assertTrue(validate_artifacts(self.root))

    def test_stale_weekly_csv_is_rejected(self):
        # Nothing compared the CSV exports with report.json, so a stale CSV passed.
        def change(rows):
            rows[0]['total'] = str(int(rows[0]['total']) + 1)
            return rows
        self.edit_csv('weekly_counts.csv', change)
        with self.assertRaisesRegex(ArtifactValidationError, 'weekly_counts.csv row 1 does not match'):
            validate_artifacts(self.root)

    def test_missing_alert_csv_row_is_rejected(self):
        self.edit_csv('alerts.csv', lambda rows: rows[:-1])
        with self.assertRaisesRegex(ArtifactValidationError, 'alerts.csv row count'):
            validate_artifacts(self.root)

    def test_prediction_that_changes_the_confusion_matrix_is_rejected(self):
        def change(rows):
            row = next(r for r in rows if r['split'] == 'test' and r['predicted_product'] == 'Credit card')
            row['predicted_product'] = 'Checking or savings account'
            return rows
        self.edit_csv('predictions.csv', change)
        with self.assertRaisesRegex(ArtifactValidationError,
                                    'product test confusion matrix is not reproducible'):
            validate_artifacts(self.root)

    def test_preview_record_not_matching_predictions_is_rejected(self):
        def change(report):
            record = next(r for r in report['records'] if r['split'] == 'train')
            record['confidence'] = round(record['confidence'] - 0.2, 4)
        self.edit_report(change)
        with self.assertRaisesRegex(ArtifactValidationError, 'does not match predictions.csv'):
            validate_artifacts(self.root)

    def test_checks_still_run_with_python_optimizations(self):
        # `python -O` strips assert statements; the validator must not depend on them.
        self.edit_report(lambda r: r['summary'].__setitem__('alerts', r['summary']['alerts'] + 1))
        code = (
            'import sys; from complaint_intelligence.validate import validate_artifacts, '
            'ArtifactValidationError\n'
            'try:\n    validate_artifacts(sys.argv[1])\n'
            'except ArtifactValidationError as exc:\n    print(exc); sys.exit(3)\n'
        )
        env = {**os.environ, 'PYTHONPATH': str(ROOT)}
        result = subprocess.run([sys.executable, '-O', '-c', code, str(self.root)],
                                capture_output=True, text=True, env=env, check=False)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('Alert count mismatch', result.stdout)

    def test_cli_reports_failure_without_traceback(self):
        self.edit_report(lambda r: r['summary'].__setitem__('alerts', r['summary']['alerts'] + 1))
        code = (
            'import functools, sys\n'
            'import complaint_intelligence.validate as v\n'
            'v.validate_artifacts = functools.partial(v.validate_artifacts, sys.argv[1])\n'
            'from complaint_intelligence.cli import main\n'
            'sys.argv = ["complaint-intelligence", "validate"]\n'
            'main()\n'
        )
        result = subprocess.run([sys.executable, '-c', code, str(self.root)],
                                capture_output=True, text=True, cwd=ROOT, check=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('Artifact validation failed: Alert count mismatch', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

if __name__ == '__main__':
    unittest.main()
