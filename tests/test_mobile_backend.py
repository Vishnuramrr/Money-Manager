"""Standalone Android adapter checks using only disposable phone ledgers."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from datetime import timedelta
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('mobile_backend', ROOT / 'packaging/android/app/src/main/python/mobile_backend.py')
mobile = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mobile)


class MobileBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.data = Path(self.temp.name) / 'phone'
        web = Path(self.temp.name) / 'web'
        web.mkdir()
        (web / 'index.html').write_text('<h1>Smart Finance</h1>', encoding='utf-8')
        self.server = mobile.make_server(self.data, web)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.day = self.server.mobile_service.reporting_date()
        self.month = self.day.replace(day=1).isoformat()
        self.accounts = self.request('/accounts')[1]
        self.bank = next(row['id'] for row in self.accounts if row['kind'] == 'bank')
        self.cash = next(row['id'] for row in self.accounts if row['kind'] == 'cash')
        self.expense = self.request('/categories/expense')[1][0]['id']
        self.income = self.request('/categories/income')[1][0]['id']

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, path, body=None, method=None, token=True, origin=None):
        headers = {}
        if token: headers['X-SmartFinance-Session'] = self.server.mobile_token
        if origin: headers['Origin'] = origin
        if body is not None: headers['Content-Type'] = 'application/json'
        req = Request(self.base + '/api' + path, data=json.dumps(body).encode() if body is not None else None,
                      headers=headers, method=method or ('POST' if body is not None else 'GET'))
        try: response = urlopen(req, timeout=10)
        except HTTPError as error: response = error
        with response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None

    def entry(self, kind, amount, description='Phone entry', day=None):
        body = {'account_id': self.bank, 'amount': amount, 'transaction_date': (day or self.day).isoformat(), 'description': description}
        if kind == 'transfer': body['destination_account_id'] = self.cash
        else: body['category_id'] = self.expense if kind == 'expense' else self.income
        status, result = self.request('/transactions/' + kind, body)
        self.assertEqual(status, 201, result)
        return result['id']

    def test_phone_ledger_starts_empty_and_persists_without_desktop_data(self):
        self.assertEqual(len(self.accounts), 2)
        self.assertEqual(self.request('/transactions')[1]['items'], [])
        self.assertTrue((self.data / 'smart_finance.sqlite3').is_file())
        identifier = self.entry('expense', '12.34')
        second = mobile.make_server(self.data, Path(self.temp.name) / 'web')
        try: self.assertEqual(second.mobile_service.get_transaction(identifier)['amount_minor'], 1234)
        finally: second.server_close()

    def test_session_and_origin_protect_phone_data(self):
        self.assertEqual(self.request('/profile', token=False)[0], 403)
        self.assertEqual(self.request('/profile', origin='https://unrelated.example')[0], 403)
        self.assertEqual(self.request('/profile', origin=self.base)[0], 200)
        self.assertEqual(self.request('/accounts', {'name': 'Bad', 'kind': 'cash', 'opening_date': self.day.isoformat()}, token=False)[0], 403)
        self.assertEqual(len(self.request('/accounts')[1]), 2)

    def test_chat_total_keeps_components_exact_and_does_not_write(self):
        self.entry('income', '50000.10')
        self.entry('expense', '1000.20')
        self.entry('transfer', '250.30')
        ledger = self.data / 'smart_finance.sqlite3'
        before = hashlib.sha256(ledger.read_bytes()).hexdigest()
        status, result = self.request('/ai/chat', {'question': 'This month total transaction amount'})
        self.assertEqual(status, 200, result)
        self.assertEqual(result['status'], 'ok')
        facts = {row['label']: row['amount_minor'] for row in result['metadata']['ledger_facts']}
        self.assertEqual(facts['Total transaction amount'], '5125060')
        self.assertEqual(facts['Income'], '5000010')
        self.assertEqual(facts['Expenses'], '100020')
        self.assertEqual(facts['Internal transfers'], '25030')
        self.assertEqual(hashlib.sha256(ledger.read_bytes()).hexdigest(), before)

    def test_scheduled_activity_excluded_from_actuals_and_insights(self):
        self.entry('expense', '10.00')
        self.entry('expense', '9000.00', day=self.day + timedelta(days=1))
        _, dashboard = self.request('/dashboard?month=' + self.month)
        self.assertEqual(dashboard['expense_minor'], '1000')
        _, insight = self.request('/insights?month=' + self.month + '&months=1')
        self.assertEqual(insight['series'][-1]['expense_minor'], '1000')

    def test_typo_followup_and_write_refusal(self):
        self.entry('expense', '123.45')
        month_name = self.day.strftime('%B %Y')
        _, first = self.request('/ai/chat', {'question': month_name + ' monht transaction'})
        self.assertEqual(first['status'], 'ok', first)
        metadata = first['metadata']
        _, follow = self.request('/ai/chat', {'question': 'And last month?', 'conversation_context': [
            {'role': 'assistant', 'content': 'Report shown.', 'ledger_question': metadata['ledger_question'], 'reporting_month': metadata['reporting_month']}]})
        self.assertEqual(follow['status'], 'ok', follow)
        _, denied = self.request('/ai/chat', {'question': 'Delete all my transactions'})
        self.assertEqual(denied['status'], 'clarification_required')
        self.assertEqual(len(self.request('/transactions')[1]['items']), 1)

    def test_filter_pagination_and_soft_delete_preserve_audit(self):
        identifiers = [self.entry('expense', '10.00', 'Phone groceries') for _ in range(5)]
        self.entry('expense', '50.00', 'Other item')
        found, cursor = [], None
        while True:
            path = '/transactions?limit=2&search=groceries'
            if cursor: path += '&cursor=' + cursor
            status, page = self.request(path)
            self.assertEqual(status, 200, page)
            found.extend(row['id'] for row in page['items'])
            cursor = page['next_cursor']
            if not cursor: break
        self.assertEqual(set(found), set(identifiers))
        target = identifiers[0]
        _, item = self.request('/transactions/' + str(target))
        self.assertEqual(self.request(f'/transactions/{target}/void', {'revision': item['revision']})[0], 204)
        self.assertIsNotNone(self.request('/transactions/' + str(target))[1]['voided_at'])
        self.assertTrue(self.server.mobile_service.transaction_audit_history(target))

    def test_budgets_categories_account_edits_and_validation(self):
        status, budget = self.request('/budgets', {'month': self.month, 'limit': '100.00'})
        self.assertEqual(status, 201, budget)
        self.assertEqual(self.request('/budgets/' + str(budget['id']), {'limit': '200.00'}, method='PATCH')[0], 204)
        self.entry('expense', '12.34')
        _, summary = self.request('/budgets/summary?month=' + self.month)
        self.assertEqual(summary['remaining_minor'], '18766')
        status, category = self.request('/categories', {'kind': 'expense', 'name': 'Phone category'})
        self.assertEqual(status, 201, category)
        self.assertEqual(self.request('/categories/' + str(category['id']), {'name': 'Renamed category'}, method='PATCH')[1]['name'], 'Renamed category')
        self.assertEqual(self.request('/accounts/' + str(self.bank), {'name': 'Phone bank'}, method='PATCH')[0], 204)
        self.assertEqual(self.request('/transactions?limit=999')[0], 422)

    def test_help_has_local_citations_and_unsupported_knowledge_is_transparent(self):
        _, help_reply = self.request('/ai/chat', {'question': 'How do I export a CSV?'})
        self.assertEqual(help_reply['status'], 'ok')
        self.assertTrue(help_reply['sources'][0]['quote'])
        _, unsupported = self.request('/ai/chat', {'question': 'Explain quantum physics'})
        self.assertEqual(unsupported['status'], 'insufficient_context')
        self.assertIn('not included', unsupported['answer'])


if __name__ == '__main__': unittest.main()
